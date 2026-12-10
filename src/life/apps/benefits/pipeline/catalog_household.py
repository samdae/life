"""정부24 catalog: the member's household as the condition codes see it, built from the profile, and the
profile values each code is read from. No database, no LLM.

docs/impl/32-apps-benefits-pipeline.md"""

from __future__ import annotations

from datetime import date

from life.apps.benefits.pipeline.catalog_facts import INCOME
from life.core.profile import fields as profile_fields

Trait = tuple[bool | None, tuple[str, ...], tuple[str, ...]]  # (value, fields to ask, deps)


def _has(values, option: str) -> bool | None:
    return None if values is None else option in values


def _school(ages: list[int] | None, lo: int, hi: int) -> bool | None:
    if ages is None:
        return None
    return any(lo <= a <= hi for a in ages)


class Household:
    """The owner's household as the codes see it. A trait is True when someone in the household
    has it or may have it, False when the profile rules it out, and None when it is unknown."""

    def __init__(self, profile: dict, as_of: date):
        self.p = profile
        self.d = profile_fields.derive(profile, as_of=as_of)
        self.traits: dict[str, Trait] = {}
        self._build()

    # Each trait: (value, ask, deps). `ask` are input fields that would settle an unknown value,
    # `deps` the (derived) values a "no" rests on.
    def _build(self) -> None:
        p, d = self.p, self.d
        t = self.traits
        special = p.get("special_status")
        events = p.get("planned_events")
        employment = p.get("employment_types")
        kids = d.get("children_ages")
        has_spouse = d.get("has_spouse")

        alone = self.alone()
        gender = p.get("gender")
        for code, own in (("JA0101", "남성"), ("JA0102", "여성")):
            if alone is False:
                t[code] = (True, (), ())
            elif gender is None:
                t[code] = (None, ("gender",), ("gender",))
            elif gender == own:
                t[code] = (True, (), ())
            elif alone:
                t[code] = (False, (), ("gender", "household_size", "has_spouse", "children_count"))
            else:
                t[code] = (None, ("household_size",), ("gender", "household_size"))

        band = p.get("income_band")
        for i, code in enumerate(INCOME):
            if band is None:
                t[code] = (None, ("income_band",), ("income_band",))
            else:
                t[code] = (profile_fields.INCOME_BANDS.index(band) == i, (), ("income_band",))

        expecting = p.get("expecting_child")
        birth_planned = _has(events, "출산")
        if expecting or birth_planned or _has(events, "결혼"):
            t["JA0301"] = (True, (), ())
        elif has_spouse and (d.get("age") or 99) <= 45:
            t["JA0301"] = (True, (), ())  # 난임 is not in the profile: married and young may
        elif expecting is None and events is None:
            t["JA0301"] = (None, ("expecting_child",), ("expecting_child", "planned_events"))
        else:
            t["JA0301"] = (False, (), ("expecting_child", "planned_events", "has_spouse", "age"))

        if expecting or birth_planned:
            t["JA0302"] = (True, (), ())
        elif expecting is None:
            t["JA0302"] = (None, ("expecting_child",), ("expecting_child",))
        else:
            t["JA0302"] = (False, (), ("expecting_child", "planned_events"))

        if expecting or birth_planned or (kids is not None and any(a <= 2 for a in kids)):
            t["JA0303"] = (True, (), ())
        elif kids is None or expecting is None:
            ask = tuple(k for k, v in (("children_birth_years", kids), ("expecting_child", expecting)) if v is None)
            t["JA0303"] = (None, ask, ("children_ages", "expecting_child"))
        else:
            t["JA0303"] = (False, (), ("children_ages", "expecting_child", "planned_events"))

        for code, option in (("JA0313", "농업인"), ("JA0314", "어업인"), ("JA0315", "축산업인"),
                             ("JA0316", "임업인"), ("JA0329", "국가보훈대상자"), ("JA0330", "질병·질환자"),
                             ("JA0401", "다문화가족"), ("JA0402", "북한이탈주민")):
            value = _has(special, option)
            t[code] = (value, ("special_status",) if value is None else (), ("special_status",))

        for code, lo, hi in (("JA0317", 6, 13), ("JA0318", 12, 16), ("JA0319", 15, 19)):
            value = _school(kids, lo, hi)
            t[code] = (value, ("children_birth_years",) if value is None else (), ("children_ages",))

        student = _has(employment, "학생")
        older_kid = _school(kids, 18, 30)
        if student or older_kid:
            t["JA0320"] = (True, (), ())
        elif student is None or older_kid is None:
            ask = tuple(k for k, v in (("employment_types", student), ("children_birth_years", older_kid)) if v is None)
            t["JA0320"] = (None, ask, ("employment_types", "children_ages"))
        else:
            t["JA0320"] = (False, (), ("employment_types", "children_ages"))

        spouse_income = p.get("spouse_has_income")
        employee = d.get("is_employee")
        if employee or (has_spouse and spouse_income):
            t["JA0326"] = (True, (), ())
        elif employee is None:
            t["JA0326"] = (None, ("employment_types",), ("employment_types",))
        elif has_spouse and spouse_income is None:
            t["JA0326"] = (None, ("spouse_has_income",), ("employment_types", "spouse_has_income"))
        else:
            t["JA0326"] = (False, (), ("employment_types", "has_spouse", "spouse_has_income"))

        seeking = (_has(employment, "무직·구직 중") or p.get("job_changed_this_year") is True
                   or _has(events, "이직·퇴사") or (has_spouse and spouse_income is False))
        if seeking:
            t["JA0327"] = (True, (), ())
        elif employment is None:
            t["JA0327"] = (None, ("employment_types",), ("employment_types",))
        else:
            t["JA0327"] = (False, (), ("employment_types", "job_changed_this_year", "planned_events",
                                       "has_spouse", "spouse_has_income"))

        disabled = (p.get("disabled_self"), p.get("disabled_family"))
        if any(disabled):
            t["JA0328"] = (True, (), ())
        elif None in disabled:
            ask = tuple(k for k, v in zip(("disabled_self", "disabled_family"), disabled) if v is None)
            t["JA0328"] = (None, ask, ("disabled_self", "disabled_family"))
        else:
            t["JA0328"] = (False, (), ("disabled_self", "disabled_family"))

        single_parent = _has(special, "한부모·조손가정")
        if single_parent or (p.get("marital_status") in ("미혼", "이혼", "사별") and (d.get("children_count") or 0) > 0):
            t["JA0403"] = (True, (), ())
        elif single_parent is None:
            t["JA0403"] = (None, ("special_status",), ("special_status",))
        else:
            t["JA0403"] = (False, (), ("special_status", "marital_status", "children_count"))

        t["JA0404"] = (alone, ("household_size",) if alone is None else (), ("household_size", "has_spouse",
                                                                             "children_count"))
        count = d.get("children_count")
        if count is not None and (count >= 2 or (count == 1 and expecting)):
            t["JA0411"] = (True, (), ())
        elif count is None:
            t["JA0411"] = (None, ("children_birth_years",), ("children_count",))
        else:
            t["JA0411"] = (False, (), ("children_count", "expecting_child"))

        homeless = d.get("is_homeless")
        t["JA0412"] = (homeless, ("houses_owned",) if homeless is None else (), ("is_homeless",))
        t["JA0413"] = (True, (), ())  # 신규전입: not in the profile, let through
        parents = p.get("dependent_parents_count")
        if isinstance(parents, int):
            t["JA0414"] = (parents > 0, (), ("dependent_parents_count",))
        else:
            t["JA0414"] = (None, ("dependent_parents_count",), ("dependent_parents_count",))

        owner = d.get("is_business_owner")
        if owner or _has(events, "창업"):
            t["business"] = (True, (), ())
        elif owner is None:
            t["business"] = (None, ("employment_types",), ("employment_types",))
        else:
            t["business"] = (False, (), ("employment_types", "planned_events"))

    def alone(self) -> bool | None:
        p, d = self.p, self.d
        size = p.get("household_size")
        if isinstance(size, int):
            return size <= 1
        others = (d.get("has_spouse"), d.get("children_count"), p.get("dependent_parents_count"))
        if others[0] or (others[1] or 0) > 0 or (others[2] or 0) > 0:
            return False
        if others == (False, 0, 0):
            return True
        return None

    def ages(self) -> list[tuple[tuple[int, int] | None, str | None]]:
        """Age span of each household member ((age, age) for a known age), with the input field
        that would tell an unknown one."""
        p, d = self.p, self.d
        out: list[tuple[tuple[int, int] | None, str | None]] = []
        age = d.get("age")
        out.append(((age, age), None) if age is not None else (None, "birth_year"))
        has_spouse = d.get("has_spouse")
        if has_spouse is None:
            out.append((None, "marital_status"))
        elif has_spouse:
            spouse = d.get("spouse_age")
            out.append(((spouse, spouse), None) if spouse is not None else (None, "spouse_birth_year"))
        kids = d.get("children_ages")
        if kids is None:
            out.append((None, "children_birth_years"))
        else:
            out += [((a, a), None) for a in kids]
        if p.get("expecting_child") or _has(p.get("planned_events"), "출산"):
            out.append(((0, 0), None))
        parents = p.get("dependent_parents_count")
        if parents is None:
            out.append((None, "dependent_parents_count"))
        elif parents > 0:
            out.append((((age or 20) + 18, 110), None))
        return out


AGE_DEPS = ("age", "has_spouse", "spouse_age", "children_ages", "expecting_child", "dependent_parents_count")
_HOUSEHOLD = ("household_size", "has_spouse", "children_count", "dependent_parents_count")
# Profile values each code is read from, whatever the answer was.
CODE_FIELDS: dict[str, tuple[str, ...]] = {
    "JA0101": ("gender", *_HOUSEHOLD), "JA0102": ("gender", *_HOUSEHOLD),
    **{code: ("income_band",) for code in INCOME},
    "JA0301": ("expecting_child", "planned_events", "has_spouse", "age"),
    "JA0302": ("expecting_child", "planned_events"),
    "JA0303": ("expecting_child", "planned_events", "children_ages"),
    **{code: ("special_status",) for code in ("JA0313", "JA0314", "JA0315", "JA0316", "JA0329", "JA0330",
                                              "JA0401", "JA0402")},
    "JA0317": ("children_ages",), "JA0318": ("children_ages",), "JA0319": ("children_ages",),
    "JA0320": ("employment_types", "children_ages"),
    "JA0326": ("employment_types", "has_spouse", "spouse_has_income"),
    "JA0327": ("employment_types", "job_changed_this_year", "planned_events", "has_spouse", "spouse_has_income"),
    "JA0328": ("disabled_self", "disabled_family"),
    "JA0403": ("special_status", "marital_status", "children_count"),
    "JA0404": _HOUSEHOLD,
    "JA0411": ("children_count", "expecting_child"),
    "JA0412": ("is_homeless",),
    "JA0414": ("dependent_parents_count",),
}
