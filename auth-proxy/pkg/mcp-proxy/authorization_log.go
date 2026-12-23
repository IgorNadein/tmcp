package mcpproxy

import (
	"net/http"
	"strings"
	"sync/atomic"
	"time"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
)

// Log arrival before authentication and completion separately. Do not log
// form contents, request paths with session IDs, headers, or redirect URLs.
func authorizationSubmissionLog(logger *zap.Logger) gin.HandlerFunc {
	var sequence atomic.Uint64
	return func(c *gin.Context) {
		kind := ""
		if c.Request.Method == http.MethodPost {
			switch {
			case c.Request.URL.Path == "/.auth/login":
				kind = "login"
			case strings.HasPrefix(c.Request.URL.Path, "/.idp/auth/"):
				kind = "consent"
			}
		}
		if kind == "" {
			c.Next()
			return
		}
		id := sequence.Add(1)
		started := time.Now()
		logger.Info("OAuth submission received", zap.Uint64("submission", id), zap.String("kind", kind))
		c.Next()
		logger.Info("OAuth submission completed", zap.Uint64("submission", id), zap.String("kind", kind),
			zap.Int("http_status", c.Writer.Status()), zap.Duration("elapsed", time.Since(started)),
			zap.Bool("context_cancelled", c.Request.Context().Err() != nil))
	}
}
