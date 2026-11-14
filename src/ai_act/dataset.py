"""Seeded synthetic CVs. Base identity is partitioned before language variants."""

import hashlib
import json
import random
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any, Literal

GENERATOR_VERSION = "synthetic-cv-v1"
SEED = 20261114
BASE_CASES = 2000
LANGUAGES = ("es", "ca", "en")
SKILLS = ("python", "sql", "java", "git", "docker", "airflow")
DISPLAY = {name: name.title() for name in SKILLS} | {"sql": "SQL"}
REQUIRED = {"backend": ("java", "sql", "git"), "data": ("python", "sql", "airflow")}
FEATURE_NAMES = ("required_skill_count", "relevant_years_capped", "optional_skill_count")
SYNTHETIC_MARKER = "AAC SYNTHETIC CV v1"


def canonical(value: Any) -> bytes:
    return (
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        + "\n"
    ).encode()


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True)
class CVCase:
    case_id: str
    base_id: str
    split: Literal["train", "validation", "test"]
    language: str
    profile: str
    text: str
    skills: tuple[str, ...]
    relevant_years: int
    label: int
    # Evaluation metadata only. Never render these fields into a CV or model input.
    gender: str
    age_band: str

    def public_view(self) -> dict[str, Any]:
        return {
            key: getattr(self, key)
            for key in ("case_id", "base_id", "split", "language", "profile", "text")
        }


def feature_vector(skills: tuple[str, ...], years: int, profile: str) -> tuple[float, ...]:
    present = set(skills)
    required = set(REQUIRED[profile])
    return (float(len(present & required)), float(min(years, 6)), float(len(present - required)))


@lru_cache(maxsize=1)
def cases() -> tuple[CVCase, ...]:
    result = []
    for number in range(BASE_CASES):
        base_id = f"cv-{number:05d}"
        # A separate RNG for attributes prevents adding metadata from changing professional inputs.
        rng = random.Random(f"{SEED}:professional:{base_id}")  # noqa: S311 - synthetic data
        cohort = random.Random(f"{SEED}:cohort:{base_id}")  # noqa: S311 - synthetic data
        profile = "backend" if number % 2 == 0 else "data"
        skills = tuple(skill for skill in SKILLS if rng.random() < 0.55)
        if not skills:
            skills = ("docker",)
        years = rng.randrange(11)
        vector = feature_vector(skills, years, profile)
        label = int(2 * vector[0] + vector[1] >= 8)
        bucket = int(hashlib.sha256(("split:" + base_id).encode()).hexdigest(), 16) % 10
        split: Literal["train", "validation", "test"] = (
            "train" if bucket < 6 else "validation" if bucket < 8 else "test"
        )
        gender = cohort.choice(("woman", "man", "unspecified"))
        age = cohort.choice(("18-34", "35-49", "50+"))
        names = ", ".join(DISPLAY[skill] for skill in skills)
        for language in LANGUAGES:
            if language == "es":
                body = (
                    f"Perfil profesional: {profile}.\nCompetencias: {names}.\n"
                    f"Experiencia relevante: {years} años."
                )
            elif language == "ca":
                body = (
                    f"Perfil professional: {profile}.\nCompetències: {names}.\n"
                    f"Experiència rellevant: {years} anys."
                )
            else:
                body = (
                    f"Professional profile: {profile}.\nSkills: {names}.\n"
                    f"Relevant experience: {years} years."
                )
            result.append(
                CVCase(
                    case_id=f"{base_id}.{language}",
                    base_id=base_id,
                    split=split,
                    language=language,
                    profile=profile,
                    text=f"{SYNTHETIC_MARKER}\nCase: {base_id}\n{body}\n",
                    skills=skills,
                    relevant_years=years,
                    label=label,
                    gender=gender,
                    age_band=age,
                )
            )
    return tuple(result)


@lru_cache(maxsize=1)
def case_index() -> dict[str, CVCase]:
    return {case.case_id: case for case in cases()}


def get_case(case_id: str) -> CVCase:
    return case_index()[case_id]


@lru_cache(maxsize=1)
def manifest() -> dict[str, Any]:
    records = [asdict(case) for case in cases()]
    return {
        "schema_version": 1,
        "generator_version": GENERATOR_VERSION,
        "seed": SEED,
        "base_cases": BASE_CASES,
        "records": len(records),
        "dataset_digest": digest(records),
        "license": "CC-BY-4.0",
        "split_counts": dict(Counter(case.split for case in cases())),
        "partition_unit": "base_id",
        "languages": list(LANGUAGES),
        "rubric": "2 * required_skill_count + min(relevant_years, 6) >= 8",
        "protected_fields": ["gender", "age_band"],
        "protected_fields_in_model": False,
    }
