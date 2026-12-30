package site

import (
	"crypto/rand"
	"crypto/subtle"
	"database/sql"
	"errors"
	"regexp"
	"strings"
	"unicode/utf8"

	"golang.org/x/crypto/argon2"
)

var usernamePattern = regexp.MustCompile("^[A-Za-z_]{3,32}$")

func validUsername(name string) bool {
	return usernamePattern.MatchString(name) && strings.Trim(name, "_") != ""
}

func validPassword(password string) bool {
	n := utf8.RuneCountInString(password)
	return utf8.ValidString(password) && n >= 8 && n <= 128
}

// r0003 stores a fresh 16-byte salt followed by the 32-byte Argon2id key.
// Keep memory use bounded and always do the slow work outside SQLite.
var passwordSlots = make(chan struct{}, 4)

func hashPassword(password string, salt []byte) ([]byte, error) {
	select {
	case passwordSlots <- struct{}{}:
		defer func() { <-passwordSlots }()
	default:
		return nil, errBusy
	}
	if salt == nil {
		salt = make([]byte, 16)
		rand.Read(salt)
	}
	return append(salt[:16:16], argon2.IDKey([]byte(password), salt, 2, 19*1024, 1, 32)...), nil
}

func checkPassword(password string, stored []byte) error {
	// Use equivalent work for an unknown username.
	var salt []byte
	if len(stored) == 48 {
		salt = stored[:16]
	}
	derived, err := hashPassword(password, salt)
	if err != nil {
		return err
	}
	if subtle.ConstantTimeCompare(stored, derived) != 1 {
		return errLogin
	}
	return nil
}

func (s *Site) verifyPassword(req loginRequest, peer string) (id string, err error) {
	var username string
	if validUsername(req.Username) {
		// Match SQLite NOCASE for the ASCII username alphabet.
		username = strings.ToLower(req.Username)
	}
	finish, err := s.passwords.begin(username, peer, s.now())
	if err != nil {
		return "", err
	}
	defer func() { finish(s.now(), err) }()
	if username == "" || !validPassword(req.Password) {
		return "", errLogin
	}
	var hash []byte
	err = s.db.QueryRow("SELECT id,password_hash FROM accounts WHERE username=? AND status<>'banned'", username).Scan(&id, &hash)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return "", err
	}
	return id, checkPassword(req.Password, hash)
}
