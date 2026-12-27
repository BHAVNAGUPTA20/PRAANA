"""Read-only view of an episode's data for rule evaluation."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m

GI_CODES = {"gastrectomy", "oesophagogastrectomy", "right_hemicolectomy", "left_hemicolectomy", "sigmoid_colectomy",
            "anterior_resection", "low_anterior_resection", "apr", "total_colectomy", "small_bowel_resection", "hartmann",
            "ileostomy_formation", "colostomy_formation", "bowel_resection_other"}
UPPER_GI = {"gastrectomy", "oesophagogastrectomy"}
COLORECTAL = {"right_hemicolectomy", "left_hemicolectomy", "sigmoid_colectomy", "anterior_resection", "low_anterior_resection",
              "apr", "total_colectomy", "hartmann"}
RECTAL = {"anterior_resection", "low_anterior_resection", "apr"}
GYN_URO_CODES = {"hysterectomy_simple", "radical_hysterectomy", "ovarian_cytoreduction", "radical_pelvic_exenteration",
                 "partial_cystectomy", "bladder_repair", "ureteric_reimplant", "ureteric_repair", "pelvic_lymphadenectomy"}
GYN = {"hysterectomy_simple", "radical_hysterectomy", "ovarian_cytoreduction", "radical_pelvic_exenteration", "pelvic_lymphadenectomy"}

PROCEDURE_CATALOGUE = sorted(GI_CODES | GYN_URO_CODES)


class Incomplete(Exception):
    def __init__(self, missing):
        super().__init__(", ".join(missing))
        self.missing = missing


class Facts:
    def __init__(self, db: Session, episode: m.Episode, now: datetime | None = None):
        self.db, self.ep = db, episode
        self.now = now or datetime.now(timezone.utc)
        self.person = db.get(m.Person, episode.person_id)
        self._obs = None

    # ---------- observations
    def _load(self):
        if self._obs is None:
            rows = self.db.execute(select(m.Observation).where(m.Observation.episode_id == self.ep.id, m.Observation.superseded_by.is_(None))
                                   .order_by(m.Observation.collected_at)).scalars().all()
            self._obs = {}
            for o in rows:
                self._obs.setdefault(o.param_id, []).append(o)
        return self._obs

    def latest(self, cln):
        s = self._load().get(cln)
        return s[-1] if s else None

    def val(self, cln, default=None):
        o = self.latest(cln)
        return o.value.get("v") if o else default

    def series(self, cln):
        return self._load().get(cln, [])

    def need(self, *clns):
        missing = [c for c in clns if self.latest(c) is None]
        if missing:
            raise Incomplete(missing)
        return [self.val(c) for c in clns]

    # ---------- instruments
    def instrument(self, scr):
        return self.db.execute(select(m.InstrumentResponse).where(m.InstrumentResponse.episode_id == self.ep.id, m.InstrumentResponse.scr_id == scr)
                               .order_by(m.InstrumentResponse.collected_at.desc())).scalars().first()

    def instruments(self, scr):
        return self.db.execute(select(m.InstrumentResponse).where(m.InstrumentResponse.episode_id == self.ep.id, m.InstrumentResponse.scr_id == scr)
                               .order_by(m.InstrumentResponse.collected_at)).scalars().all()

    # ---------- episode context
    @property
    def age(self):
        if not self.person or not self.person.dob:
            return None
        d = self.person.dob
        t = self.now.date()
        return t.year - d.year - ((t.month, t.day) < (d.month, d.day))

    def procedure(self, kind="actual"):
        return self.db.execute(select(m.Procedure).where(m.Procedure.episode_id == self.ep.id, m.Procedure.kind == kind)
                               .order_by(m.Procedure.created_at.desc())).scalars().first()

    @property
    def codes(self):
        p = self.procedure("actual") or self.procedure("planned")
        return set(p.codes or []) if p else set()

    @property
    def modules(self):
        return {a.module for a in self.db.execute(select(m.ModuleActivation).where(m.ModuleActivation.episode_id == self.ep.id, m.ModuleActivation.active.is_(True))).scalars()}

    def hours_since_surgery(self):
        p = self.procedure("actual")
        t = (p.end_time if p and p.end_time else self.ep.surgery_date)
        return None if not t else (self.now - t).total_seconds() / 3600

    def pod(self):
        h = self.hours_since_surgery()
        return None if h is None else int(h // 24)

    def days_to_surgery(self):
        return None if not self.ep.surgery_date else (self.ep.surgery_date - self.now).total_seconds() / 86400

    def rows(self, model, *where):
        q = select(model).where(model.episode_id == self.ep.id, *where)
        return self.db.execute(q).scalars().all()
