# Dummy Department Service

This standalone demo API serves a synthetic TIN registration form for GovAI's MCP tools. The fillable sample PDF groups applicant details, address, and contact information. Use synthetic values when filling it.

## Run locally

From the repository root, using Go 1.26 or later:

```powershell
cd backend/services/dummy-department-service
go run ./cmd/api
```

The default base URL is `http://127.0.0.1:5004`. Set `DUMMY_DEPARTMENT_ADDR` to override the listen address. The service needs no database, credentials, or other GovAI services.

Run `go test ./...` from the service directory.

Open [the demo application](http://127.0.0.1:5004/application) to enter and check fictional details on one page. The preview holds the values on the page until it is reloaded.

## API contract for MCP

| Department endpoint | MCP tool | Success response |
|---|---|---|
| `GET /services` | `list_department_services` | JSON catalogue |
| `GET /forms/{form_id}` | `get_application_form` | JSON form schema |
| `GET /forms/{form_id}/requirements` | `get_required_documents` | JSON document requirements and validation rules |
| `GET /forms/{form_id}/document` | `get_form_document` | PDF attachment |

The form ID is `demo_tin_registration` and the version is the string `"1.0"`. The catalogue's `form_id` can be used in the three form routes.

### List services

```json
{
  "services": [
    {
      "service_id": "demo_tin_registration",
      "title": "Demo TIN Registration",
      "form_id": "demo_tin_registration",
      "form_version": "1.0"
    }
  ]
}
```

### Get form

```json
{
  "form_id": "demo_tin_registration",
  "version": "1.0",
  "title": "Demo TIN Registration",
  "fields": [
    {"name": "full_name", "type": "string", "required": true},
    {"name": "nic_number", "type": "string", "required": true},
    {"name": "date_of_birth", "type": "date", "required": true, "format": "date"},
    {"name": "gender", "type": "string", "required": true},
    {"name": "nationality", "type": "string", "required": true},
    {"name": "preferred_language", "type": "string", "required": true},
    {"name": "address_line_1", "type": "string", "required": true},
    {"name": "address_line_2", "type": "string", "required": false},
    {"name": "district", "type": "string", "required": true},
    {"name": "province", "type": "string", "required": true},
    {"name": "mobile_number", "type": "string", "required": true},
    {"name": "email", "type": "string", "required": true, "format": "email"}
  ]
}
```

### Get requirements

```json
{
  "form_id": "demo_tin_registration",
  "version": "1.0",
  "required_documents": [
    {"document_type": "nic", "title": "National Identity Card"}
  ],
  "validation_rules": [
    {"name": "full_name", "type": "string", "required": true},
    {"name": "nic_number", "type": "string", "required": true},
    {"name": "date_of_birth", "type": "date", "required": true, "format": "date"},
    {"name": "gender", "type": "string", "required": true},
    {"name": "nationality", "type": "string", "required": true},
    {"name": "preferred_language", "type": "string", "required": true},
    {"name": "address_line_1", "type": "string", "required": true},
    {"name": "address_line_2", "type": "string", "required": false},
    {"name": "district", "type": "string", "required": true},
    {"name": "province", "type": "string", "required": true},
    {"name": "mobile_number", "type": "string", "required": true},
    {"name": "email", "type": "string", "required": true, "format": "email"}
  ]
}
```

`date` uses the `YYYY-MM-DD` calendar-date format. Address line 2 is optional. The remaining fields are required. Use strings for NIC and mobile numbers to preserve leading zeros. Draft validation against these rules, draft storage and retrieval, and citizen ownership checks belong to core-service.

### Download the form

```powershell
curl.exe --fail --output demo_tin_registration_v1.0.pdf http://127.0.0.1:5004/forms/demo_tin_registration/document
```

The response is `application/pdf` with the attachment filename `demo_tin_registration_v1.0.pdf`.

### Errors

An unknown ID on any of the three form routes returns HTTP 404 and JSON:

```json
{"code": "form_not_found", "error": "Form not found"}
```

Unsupported methods on these routes return HTTP 405.
