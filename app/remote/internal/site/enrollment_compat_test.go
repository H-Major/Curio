package site

import (
	"io"
	"testing"
)

func removeQuotaSchema(t *testing.T, s *Site) {
	t.Helper()
	_, err := s.db.Exec(`DROP TABLE usage_day;
        ALTER TABLE plans DROP COLUMN normal_bytes_per_second;
        ALTER TABLE plans DROP COLUMN daily_bytes;
        DELETE FROM schema_migrations WHERE version=7;
        UPDATE site SET schema_version=6`)
	require(t, err)
}

func TestEnrollmentRetryMigration(t *testing.T) {
	for _, version := range []int{4, 5} {
		t.Run(string(rune('0'+version)), func(t *testing.T) {
			s, path := fixture(t, "invite_code")
			_, err := s.db.Exec("UPDATE site SET registration_total=3, registration_left=3 WHERE id=1")
			require(t, err)
			original := randomEnrollment("old-invitation")
			stored := original
			stored.Invite = ""
			account, created, err := s.enroll(stored, "initial")
			require(t, err)
			if !created {
				t.Fatal("fixture account was not created")
			}
			removeQuotaSchema(t, s)
			if version == 4 {
				_, err = s.db.Exec(`ALTER TABLE site DROP COLUMN registration_plan;
                    ALTER TABLE enrollments DROP COLUMN legacy_ignore_invite;
                    DELETE FROM schema_migrations WHERE version>=5;
                    UPDATE site SET schema_version=4`)
			} else {
				_, err = s.db.Exec(`ALTER TABLE enrollments DROP COLUMN legacy_ignore_invite;
                    DELETE FROM schema_migrations WHERE version=6;
                    UPDATE site SET schema_version=5`)
			}
			require(t, err)
			require(t, s.restore(s.Config().Origin))
			require(t, s.startManagement(path, io.Discard, false))
			require(t, s.restore(s.Config().Origin))
			id, created, err := s.enroll(original, "replay")
			if version == 4 {
				if err != nil || created || id != account {
					t.Fatalf("legacy retry: %q %v %v", id, created, err)
				}
				wrong := original
				wrong.Password = secret(32)
				if _, _, err := s.enroll(wrong, "wrong-password"); err != errConflict {
					t.Fatalf("wrong password: %v", err)
				}
			} else if err != errConflict {
				t.Fatalf("r0005 retry must remain strict: %v", err)
			}
			fresh := randomEnrollment("")
			_, created, err = s.enroll(fresh, "new")
			require(t, err)
			if !created {
				t.Fatal("new account was not created")
			}
			fresh.Invite = "different"
			if _, _, err := s.enroll(fresh, "changed"); err != errConflict {
				t.Fatalf("new retry must remain strict: %v", err)
			}
		})
	}
}

func TestEnrollmentRetryMigrationIsAtomic(t *testing.T) {
	s, path := fixture(t, "invite_code")
	// An unexpected existing column forces the r0006 step to fail after r0005 starts.
	_, err := s.db.Exec(`ALTER TABLE site DROP COLUMN registration_plan;
        DELETE FROM schema_migrations WHERE version>=5;
        UPDATE site SET schema_version=4`)
	require(t, err)
	if err := s.startManagement(path, io.Discard, false); err == nil {
		t.Fatal("expected migration failure")
	}
	var version, migrated, columns int
	require(t, s.db.QueryRow("SELECT schema_version FROM site").Scan(&version))
	require(t, s.db.QueryRow("SELECT count(*) FROM schema_migrations WHERE version>=5").Scan(&migrated))
	require(t, s.db.QueryRow("SELECT count(*) FROM pragma_table_info('site') WHERE name='registration_plan'").Scan(&columns))
	if version != 4 || migrated != 0 || columns != 0 {
		t.Fatalf("partial migration: version=%d migrations=%d columns=%d", version, migrated, columns)
	}
}
