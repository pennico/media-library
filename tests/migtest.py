"""Testing a migration with data in the database: a scratch database migrated up to the version before it, rows
put in as they were then, the migration applied, and what it did to them checked.

    with migtest.scratch(cfg, upto=32) as s:
        with db.connect(s.cfg) as conn:
            ...rows as 0032 left them...
        s.migrate(33)          # or s.migrate() for every migration
        ...check...
"""
import contextlib
import dataclasses
import os
import shutil
import tempfile
import uuid

from medialib import bootstrap, migrate


class Scratch:
    def __init__(self, cfg, folder):
        self.cfg, self.folder = cfg, folder

    def migrate(self, upto=None):
        """Apply the migrations up to `upto` (all when None). -> [versions applied]"""
        for f in migrate.files():
            name = "{:04d}_{}.sql".format(f["version"], f["name"])
            if (upto is None or f["version"] <= upto) and not os.path.exists(os.path.join(self.folder, name)):
                shutil.copy(os.path.join(migrate.MIGRATIONS_DIR, name), self.folder)
        return migrate.migrate(self.cfg, directory=self.folder, log=lambda *_: None)

    @property
    def version(self):
        return migrate.latest_version(self.folder)


@contextlib.contextmanager
def scratch(cfg, upto=None):
    """A fresh database on the test cluster with the migrations up to `upto` applied (all when None);
    dropped afterwards."""
    c = dataclasses.replace(cfg, db_name="medialib_mig_" + uuid.uuid4().hex[:8])
    folder = tempfile.mkdtemp(prefix="medialib-migrations-")
    bootstrap.bootstrap(c, log=lambda *_: None)
    try:
        s = Scratch(c, folder)
        s.migrate(upto)
        yield s
    finally:
        bootstrap.drop_database(c, c.db_name)
        shutil.rmtree(folder, ignore_errors=True)
