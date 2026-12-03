package config

import (
	"os"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/objectstorage"
)

type Photo struct {
	Storage objectstorage.Config
}

// LoadPhoto validates the private profile-photo bucket settings.
func LoadPhoto() (Photo, error) {
	c := objectstorage.Config{
		Endpoint:  os.Getenv("PROFILE_PHOTO_S3_ENDPOINT"),
		Bucket:    os.Getenv("PROFILE_PHOTO_S3_BUCKET"),
		Region:    os.Getenv("PROFILE_PHOTO_S3_REGION"),
		AccessKey: os.Getenv("PROFILE_PHOTO_S3_ACCESS_KEY"),
		SecretKey: os.Getenv("PROFILE_PHOTO_S3_SECRET_KEY"),
	}
	if c.Validate() != nil {
		return Photo{}, ErrProfileConfig
	}
	return Photo{Storage: c}, nil
}
