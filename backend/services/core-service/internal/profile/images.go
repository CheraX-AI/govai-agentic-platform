package profile

import (
	"bytes"
	"errors"
	"image"
	"image/color"
	"image/draw"
	"image/jpeg"
	_ "image/png" // registers the PNG decoder
)

// ErrInvalidImage is returned for any upload that is not a usable JPEG or PNG; it never holds image data.
var ErrInvalidImage = errors.New("invalid document image")

// Image limits and the JPEG quality of the stored copy.
const (
	MinShortSide = 400
	MinLongSide  = 600
	MaxLongSide  = 4640
	MaxPixels    = 16_100_000
	JPEGQuality  = 85

	// The document_images column limit (6 MiB) minus the seal overhead (1 + 12 + 16)
	maxStoredBytes = 6<<20 - 29
)

var (
	jpegMagic = []byte{0xFF, 0xD8, 0xFF}
	pngMagic  = []byte{0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A}
)

// PrepareImage checks a JPEG or PNG and re-encodes it as JPEG, which drops EXIF and other metadata.
func PrepareImage(data []byte, maxBytes int64) ([]byte, error) {
	if len(data) == 0 || int64(len(data)) > maxBytes {
		return nil, ErrInvalidImage
	}

	// The bytes decide the type; the declared content type is ignored
	if !bytes.HasPrefix(data, jpegMagic) && !bytes.HasPrefix(data, pngMagic) {
		return nil, ErrInvalidImage
	}

	// Read the size first, so a decompression bomb is refused before it is decoded
	config, _, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || !sizeAllowed(config.Width, config.Height) {
		return nil, ErrInvalidImage
	}

	// 16-bit PNGs decode at 8 bytes per pixel, too much memory for two parallel uploads
	switch config.ColorModel {
	case color.RGBA64Model, color.NRGBA64Model, color.Gray16Model:
		return nil, ErrInvalidImage
	}

	decoded, _, err := image.Decode(bytes.NewReader(data))
	if err != nil {
		return nil, ErrInvalidImage
	}

	// JPEG has no alpha: flatten transparency onto white
	if opaque, ok := decoded.(interface{ Opaque() bool }); !ok || !opaque.Opaque() {
		flat := image.NewRGBA(decoded.Bounds())
		draw.Draw(flat, flat.Bounds(), image.White, image.Point{}, draw.Src)
		draw.Draw(flat, flat.Bounds(), decoded, decoded.Bounds().Min, draw.Over)
		decoded = flat
	}

	var out bytes.Buffer
	if err := jpeg.Encode(&out, decoded, &jpeg.Options{Quality: JPEGQuality}); err != nil {
		return nil, ErrInvalidImage
	}

	// The stored copy must fit the column
	if out.Len() > maxStoredBytes {
		return nil, ErrInvalidImage
	}

	return out.Bytes(), nil
}

func sizeAllowed(width, height int) bool {
	short, long := width, height
	if short > long {
		short, long = long, short
	}

	return short >= MinShortSide && long >= MinLongSide && long <= MaxLongSide && width*height <= MaxPixels
}
