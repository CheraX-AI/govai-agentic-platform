package profile

import (
	"bytes"
	"image"
	"image/color"
	"image/gif"
	"image/jpeg"
	"image/png"
	"testing"
)

const testMax = 5 << 20

func solid(width, height int, fill color.Color) *image.RGBA {
	img := image.NewRGBA(image.Rect(0, 0, width, height))
	for y := 0; y < height; y++ {
		for x := 0; x < width; x++ {
			img.Set(x, y, fill)
		}
	}

	return img
}

func jpegBytes(t *testing.T, width, height int) []byte {
	t.Helper()

	var out bytes.Buffer
	if err := jpeg.Encode(&out, solid(width, height, color.RGBA{R: 200, G: 100, B: 50, A: 255}), nil); err != nil {
		t.Fatal(err)
	}

	return out.Bytes()
}

func pngBytes(t *testing.T, img image.Image) []byte {
	t.Helper()

	var out bytes.Buffer
	if err := png.Encode(&out, img); err != nil {
		t.Fatal(err)
	}

	return out.Bytes()
}

func TestPrepareImageReencodesJPEGAndPNG(t *testing.T) {
	inputs := map[string][]byte{
		"jpeg": jpegBytes(t, 800, 500),
		"png":  pngBytes(t, solid(800, 500, color.RGBA{R: 10, G: 20, B: 30, A: 255})),
	}

	for name, data := range inputs {
		out, err := PrepareImage(data, testMax)
		if err != nil || !bytes.HasPrefix(out, []byte{0xFF, 0xD8, 0xFF}) {
			t.Errorf("%s: err = %v", name, err)
		}
	}
}

func TestPrepareImageRejectsBadSizes(t *testing.T) {
	cases := map[string][]byte{
		"too small":      jpegBytes(t, 300, 300),
		"short side":     jpegBytes(t, 1000, 399),
		"long too small": jpegBytes(t, 500, 500),
		"too large side": jpegBytes(t, 4641, 400),
	}

	for name, data := range cases {
		if _, err := PrepareImage(data, testMax); err != ErrInvalidImage {
			t.Errorf("%s: err = %v", name, err)
		}
	}
}

func TestSizeAllowedPhoneSizes(t *testing.T) {
	cases := []struct {
		width, height int
		want          bool
	}{
		{4032, 3024, true}, {3024, 4032, true}, {4080, 3072, true}, {4624, 3472, true},
		{4641, 3000, false}, {4640, 3500, false}, {399, 800, false}, {600, 399, false},
	}

	for _, tc := range cases {
		if got := sizeAllowed(tc.width, tc.height); got != tc.want {
			t.Errorf("sizeAllowed(%d, %d) = %v, want %v", tc.width, tc.height, got, tc.want)
		}
	}
}

func TestPrepareImageRejectsSixteenBitPNG(t *testing.T) {
	data := pngBytes(t, image.NewRGBA64(image.Rect(0, 0, 800, 600)))

	if _, err := PrepareImage(data, testMax); err != ErrInvalidImage {
		t.Errorf("err = %v", err)
	}
}

func TestPrepareImageRejectsOtherInput(t *testing.T) {
	var gifData bytes.Buffer
	if err := gif.Encode(&gifData, solid(800, 500, color.White), nil); err != nil {
		t.Fatal(err)
	}

	data := jpegBytes(t, 800, 500)
	cases := map[string][]byte{
		"empty":     nil,
		"gif":       gifData.Bytes(),
		"random":    bytes.Repeat([]byte{1, 2, 3, 4}, 100),
		"truncated": data[:len(data)/2],
	}

	for name, input := range cases {
		if _, err := PrepareImage(input, testMax); err != ErrInvalidImage {
			t.Errorf("%s: err = %v", name, err)
		}
	}

	if _, err := PrepareImage(data, int64(len(data)-1)); err != ErrInvalidImage {
		t.Errorf("over max bytes: err = %v", err)
	}
}

func TestPrepareImageDropsExif(t *testing.T) {
	data := jpegBytes(t, 800, 500)
	segment := append([]byte{0xFF, 0xE1, 0x00, 0x10}, []byte("Exif\x00\x00synthetic")...)
	spliced := append(append(append([]byte{}, data[:2]...), segment...), data[2:]...)

	if !bytes.Contains(spliced, []byte("Exif")) {
		t.Fatal("test input has no Exif segment")
	}

	out, err := PrepareImage(spliced, testMax)
	if err != nil || bytes.Contains(out, []byte("Exif")) {
		t.Errorf("output still holds Exif or failed: %v", err)
	}
}

func TestPrepareImageFlattensTransparency(t *testing.T) {
	out, err := PrepareImage(pngBytes(t, solid(800, 500, color.NRGBA{A: 0})), testMax)
	if err != nil {
		t.Fatal(err)
	}

	if _, err := jpeg.Decode(bytes.NewReader(out)); err != nil {
		t.Errorf("output is not decodable: %v", err)
	}
}
