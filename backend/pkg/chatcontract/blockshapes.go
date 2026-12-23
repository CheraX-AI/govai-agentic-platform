package chatcontract

// The ten block shapes of version 1 and their checks.

type blockShape interface{ check() error }

var blockShapes = map[string]func() blockShape{
	"text":                func() blockShape { return &textBlock{} },
	"steps":               func() blockShape { return &stepsBlock{} },
	"document_checklist":  func() blockShape { return &checklistBlock{} },
	"office_details":      func() blockShape { return &officeBlock{} },
	"download":            func() blockShape { return &downloadBlock{} },
	"fees":                func() blockShape { return &feesBlock{} },
	"clarification":       func() blockShape { return &clarificationBlock{} },
	"notice":              func() blockShape { return &noticeBlock{} },
	"follow_up_questions": func() blockShape { return &followUpBlock{} },
	"application_draft":   func() blockShape { return &applicationDraftBlock{} },
}

type textBlock struct {
	Type string `json:"type"`
	Text string `json:"text"`
}

func (b *textBlock) check() error { return all(blockText(b.Text)) }

type step struct {
	Title *string `json:"title,omitempty"`
	Text  string  `json:"text"`
}

type stepsBlock struct {
	Type  string  `json:"type"`
	Title *string `json:"title,omitempty"`
	Items []step  `json:"items"`
}

func (b *stepsBlock) check() error {
	if !itemCount(len(b.Items), 1, MaxBlockItems) || !optional(b.Title, blockLabel) {
		return ErrResponse
	}

	for _, item := range b.Items {
		if !optional(item.Title, blockLabel) || !blockText(item.Text) {
			return ErrResponse
		}
	}

	return nil
}

type checklistItem struct {
	Text     string  `json:"text"`
	Required *bool   `json:"required"`
	Note     *string `json:"note,omitempty"`
}

type checklistBlock struct {
	Type  string          `json:"type"`
	Title *string         `json:"title,omitempty"`
	Items []checklistItem `json:"items"`
}

func (b *checklistBlock) check() error {
	if !itemCount(len(b.Items), 1, MaxBlockItems) || !optional(b.Title, blockLabel) {
		return ErrResponse
	}

	for _, item := range b.Items {
		if !blockText(item.Text) || item.Required == nil || !optional(item.Note, blockText) {
			return ErrResponse
		}
	}

	return nil
}

type officeBlock struct {
	Type    string  `json:"type"`
	Name    string  `json:"name"`
	Address *string `json:"address,omitempty"`
	Phone   *string `json:"phone,omitempty"`
	Email   *string `json:"email,omitempty"`
	Hours   *string `json:"hours,omitempty"`
	Website *string `json:"website,omitempty"`
	MapURL  *string `json:"map_url,omitempty"`
}

func (b *officeBlock) check() error {
	return all(
		blockLabel(b.Name),
		optional(b.Address, blockText),
		optional(b.Phone, blockLabel),
		optional(b.Email, blockEmail),
		optional(b.Hours, blockText),
		optional(b.Website, govURL),
		optional(b.MapURL, mapURL),
	)
}

type download struct {
	Title       string  `json:"title"`
	URL         string  `json:"url"`
	FileType    *string `json:"file_type,omitempty"`
	Description *string `json:"description,omitempty"`
	Size        *string `json:"size,omitempty"`
}

type downloadBlock struct {
	Type  string     `json:"type"`
	Items []download `json:"items"`
}

func (b *downloadBlock) check() error {
	if !itemCount(len(b.Items), 1, MaxBlockItems) {
		return ErrResponse
	}

	for _, item := range b.Items {
		if !blockLabel(item.Title) || !govURL(item.URL) || !optional(item.FileType, blockLabel) ||
			!optional(item.Description, blockText) || !optional(item.Size, blockLabel) {
			return ErrResponse
		}
	}

	return nil
}

type fee struct {
	Label    string  `json:"label"`
	Amount   string  `json:"amount"`
	Currency string  `json:"currency"`
	Note     *string `json:"note,omitempty"`
}

type feesBlock struct {
	Type           string  `json:"type"`
	Title          *string `json:"title,omitempty"`
	Items          []fee   `json:"items"`
	ProcessingTime *string `json:"processing_time,omitempty"`
}

func (b *feesBlock) check() error {
	if !itemCount(len(b.Items), 1, MaxBlockItems) || !optional(b.Title, blockLabel) ||
		!optional(b.ProcessingTime, blockLabel) {
		return ErrResponse
	}

	for _, item := range b.Items {
		if !blockLabel(item.Label) || !blockLabel(item.Amount) || !blockLabel(item.Currency) ||
			!optional(item.Note, blockText) {
			return ErrResponse
		}
	}

	return nil
}

type option struct {
	Label string `json:"label"`
}

type clarificationBlock struct {
	Type     string   `json:"type"`
	Question string   `json:"question"`
	Options  []option `json:"options"`
}

func (b *clarificationBlock) check() error {
	if !blockText(b.Question) || !itemCount(len(b.Options), MinClarifyOptions, MaxClarifyOptions) {
		return ErrResponse
	}

	for _, item := range b.Options {
		if !blockLabel(item.Label) {
			return ErrResponse
		}
	}

	return nil
}

type noticeBlock struct {
	Type  string  `json:"type"`
	Level string  `json:"level"`
	Title *string `json:"title,omitempty"`
	Text  string  `json:"text"`
}

func (b *noticeBlock) check() error {
	level := b.Level == "info" || b.Level == "important" || b.Level == "warning"
	return all(level, optional(b.Title, blockLabel), blockText(b.Text))
}

type followUpBlock struct {
	Type  string   `json:"type"`
	Items []string `json:"items"`
}

func (b *followUpBlock) check() error {
	if !itemCount(len(b.Items), 1, MaxFollowUps) {
		return ErrResponse
	}

	for _, item := range b.Items {
		if !blockLabel(item) {
			return ErrResponse
		}
	}

	return nil
}

type draftField struct {
	Name  string `json:"name"`
	Label string `json:"label"`
}

// applicationDraftBlock names a saved draft and its field labels; it never holds a value.
type applicationDraftBlock struct {
	Type    string       `json:"type"`
	DraftID string       `json:"draft_id"`
	Title   string       `json:"title"`
	Fields  []draftField `json:"fields"`
}

func (b *applicationDraftBlock) check() error {
	if !draftIDPattern.MatchString(b.DraftID) || !blockLabel(b.Title) || !itemCount(len(b.Fields), 1, MaxBlockItems) {
		return ErrResponse
	}

	for _, field := range b.Fields {
		if !fieldNamePattern.MatchString(field.Name) || !blockLabel(field.Label) {
			return ErrResponse
		}
	}

	return nil
}
