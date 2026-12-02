"""PostgreSQL regression for the 0024 -> 0025 academic fact migration."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from psycopg import errors, sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

DB_DIR = Path(__file__).resolve().parents[1]
MIGRATION = "0025_academic_fact_fields.sql"
MAKEUP = "makeup_courses"
REPEAT = "repeat_courses"
COMBINED = "makeup_or_repeat_courses"
EARLIER = datetime(2026, 1, 1, tzinfo=UTC)
LATER = datetime(2026, 1, 2, tzinfo=UTC)


def legacy_instances(conn: psycopg.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT fact_id, owner_id, category, fact_key, title, created_at, status, revoked_at"
        " FROM core.fact WHERE fact_key IN (%s, %s) ORDER BY fact_id",
        (MAKEUP, REPEAT),
    ).fetchall()


def legacy_versions(conn: psycopg.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT v.* FROM core.fact_version v JOIN core.fact f USING (fact_id)"
        " WHERE f.fact_key IN (%s, %s) ORDER BY v.id",
        (MAKEUP, REPEAT),
    ).fetchall()


class AcademicFactMigrationTest(unittest.TestCase):
    def test_migrate_0025(self) -> None:
        admin_dsn = os.environ.get("PGTEST_ADMIN_DSN")
        if not admin_dsn:
            self.skipTest("Set PGTEST_ADMIN_DSN to a test-only PostgreSQL server")

        migrations = self.enterContext(TemporaryDirectory())
        for version in range(1, 25):
            (source,) = (DB_DIR / "migrations").glob(f"{version:04d}_*.sql")
            shutil.copyfile(source, Path(migrations) / source.name)
        target = DB_DIR / "migrations" / MIGRATION
        self.assertTrue(target.is_file(), f"Missing migration: {target}")

        database = f"offerpilot_m0025_{uuid4().hex}"
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
            )
            try:
                self.check_migration(
                    make_conninfo(admin_dsn, dbname=database), migrations, target
                )
            finally:
                admin.execute(
                    sql.SQL("DROP DATABASE {}").format(sql.Identifier(database))
                )

    def check_migration(self, dsn: str, migrations: str, target: Path) -> None:
        command = [
            sys.executable,
            str(DB_DIR / "migrate.py"),
            "--dsn",
            dsn,
            "--dir",
            migrations,
            "migrate",
        ]
        subprocess.run(command, check=True)
        pairs = {
            "complete": [(MAKEUP, 2, "confirmed"), (REPEAT, 3, "confirmed")],
            "zero": [(MAKEUP, 0, "confirmed"), (REPEAT, 0, "confirmed")],
            "makeup_only": [(MAKEUP, 4, "confirmed")],
            "repeat_only": [(REPEAT, 8, "confirmed")],
            "draft": [(MAKEUP, 1, "confirmed"), (REPEAT, 6, "draft")],
            "archived": [(MAKEUP, 1, "confirmed"), (REPEAT, 6, "confirmed")],
            **{
                label: [(MAKEUP, 1, "confirmed"), (REPEAT, count, "confirmed")]
                for label, count in [
                    ("string", "6"),
                    ("negative", -1),
                    ("fraction", 1.5),
                    ("boolean", True),
                ]
            },
        }
        owners = {label: uuid4() for label in pairs}
        with psycopg.connect(dsn) as conn:
            for label, facts in pairs.items():
                owner = owners[label]
                conn.execute(
                    "INSERT INTO core.app_user (id, email, display_name, password_hash)"
                    " VALUES (%s, %s, %s, 'x')",
                    (owner, f"{label}@example.test", label),
                )
                for key, count, state in facts:
                    fact_id = uuid4()
                    revoked_at = (
                        EARLIER if label == "archived" and key == REPEAT else None
                    )
                    conn.execute(
                        "INSERT INTO core.fact (fact_id, owner_id, category, fact_key, status, revoked_at)"
                        " VALUES (%s, %s, 'academic', %s, %s, %s)",
                        (
                            fact_id,
                            owner,
                            key,
                            "revoked" if revoked_at else "active",
                            revoked_at,
                        ),
                    )
                    confirmed_at = LATER if key == REPEAT else EARLIER
                    versions = [
                        (
                            count,
                            state,
                            confirmed_at if state == "confirmed" else None,
                            None,
                        )
                    ]
                    if label == "complete" and key == MAKEUP:
                        versions = [
                            (99, "superseded", EARLIER, LATER),
                            *versions,
                            (50, "draft", None, None),
                        ]
                    for version_no, (value, status, confirmed, superseded) in enumerate(
                        versions, 1
                    ):
                        conn.execute(
                            "INSERT INTO core.fact_version (fact_id, version_no, value_text, value_json,"
                            " value_hash, confirm_status, confirmed_at, superseded_at)"
                            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                            (
                                fact_id,
                                version_no,
                                str(value),
                                Jsonb({"count": value}),
                                "a" * 64,
                                status,
                                confirmed,
                                superseded,
                            ),
                        )
            original_instances = legacy_instances(conn)
            original_versions = legacy_versions(conn)

        shutil.copyfile(target, Path(migrations) / target.name)
        subprocess.run(command, check=True)

        with psycopg.connect(dsn) as conn:
            archived = legacy_instances(conn)
            self.assertEqual(
                [row[:-2] for row in archived], [row[:-2] for row in original_instances]
            )
            for old, new in zip(original_instances, archived, strict=True):
                self.assertEqual(new[-2], "revoked")
                self.assertIsNotNone(new[-1])
                if old[-2] == "revoked":
                    self.assertEqual(new[-1], old[-1])
            self.assertEqual(legacy_versions(conn), original_versions)

            # Check all newly created facts, including any unexpected boolean or draft.
            combined = conn.execute(
                "SELECT f.owner_id, f.category, f.fact_key, f.title, f.status, f.revoked_at,"
                " v.version_no, v.value_text, v.value_json, v.value_hash,"
                " v.confirm_status, v.confirmed_at, v.superseded_at"
                " FROM core.fact f LEFT JOIN core.fact_version v USING (fact_id)"
                " WHERE f.fact_key NOT IN (%s, %s)",
                (MAKEUP, REPEAT),
            ).fetchall()
            expected = []
            for label, total in [("complete", 5), ("zero", 0)]:
                text = f"补考／重修 {total} 门"
                value = {"count": total}
                canonical = json.dumps(
                    {
                        "category": "academic",
                        "fact_key": COMBINED,
                        "title": None,
                        "value_json": value,
                        "value_text": text,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                expected.append(
                    (
                        owners[label],
                        "academic",
                        COMBINED,
                        None,
                        "active",
                        None,
                        1,
                        text,
                        value,
                        digest,
                        "confirmed",
                        LATER,
                        None,
                    )
                )
            self.assertCountEqual(combined, expected)

            with (
                self.assertRaises(errors.CheckViolation) as blocked,
                conn.transaction(),
            ):
                conn.execute(
                    "UPDATE core.fact SET status = 'active', revoked_at = NULL WHERE fact_id = %s",
                    (archived[0][0],),
                )
            self.assertEqual(
                blocked.exception.diag.constraint_name,
                "ck_fact_legacy_course_count_inactive",
            )


if __name__ == "__main__":
    unittest.main()
