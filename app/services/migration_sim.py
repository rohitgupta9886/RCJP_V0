from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class CandidateInput:
    name: str
    category: str  # General, OBC, SC, ST, EWS
    marks: float
    used_relaxation: bool = False
    relaxation_type: str = "none"  # none, fee_only, age_or_qualifying_marks


@dataclass
class SimulatedCandidateResult:
    name: str
    category: str
    marks: float
    meets_open_cutoff: bool
    used_relaxation: bool
    relaxation_type: str
    allocation_pool: str  # "Open / Unreserved Merit", "Reserved Category", "Conditional / Rule-Dependent", "Not Qualified at Cutoff"
    explanation_en: str
    explanation_hi: str


@dataclass
class SimulationOutput:
    open_cutoff: float
    open_vacancies: int
    results: List[SimulatedCandidateResult]
    open_filled: int
    mrc_migrated_count: int
    reserved_vacancies_freed_note_en: str
    reserved_vacancies_freed_note_hi: str
    is_illustrative: bool = True
    disclaimer_en: str = (
        "Illustrative simulation only — not an actual UPPSC result. "
        "Actual stage-wise migration and relaxation treatment depend on governing statutory rules and pending judicial decisions."
    )
    disclaimer_hi: str = (
        "यह केवल एक उदाहरणात्मक सिमुलेशन है — वास्तविक UPPSC परिणाम नहीं। "
        "वास्तविक चरण-वार माइग्रेशन एवं छूट का प्रभाव लागू विधिक नियमों और लंबित न्यायिक निर्णयों पर निर्भर करता है।"
    )
    summary_counts: Dict[str, int] = field(default_factory=dict)


DEFAULT_ILLUSTRATIVE_CANDIDATES: List[CandidateInput] = [
    CandidateInput(name="Candidate A", category="General", marks=110.0),
    CandidateInput(name="Candidate B", category="OBC", marks=125.0),
    CandidateInput(name="Candidate C", category="SC", marks=118.0),
    CandidateInput(name="Candidate D", category="ST", marks=105.0),
]


def simulate_merit_migration(
    open_cutoff: float = 110.0,
    candidates: List[CandidateInput] | None = None,
    open_vacancies: int = 3,
) -> SimulationOutput:
    """
    Pure domain simulation illustrating Meritorious Reserved Category (MRC) consideration
    against an open/unreserved merit standard.
    """
    items = candidates if candidates is not None else list(DEFAULT_ILLUSTRATIVE_CANDIDATES)
    sorted_items = sorted(items, key=lambda c: c.marks, reverse=True)

    open_filled = 0
    mrc_count = 0
    results: List[SimulatedCandidateResult] = []
    freed_by_category: Dict[str, int] = {}

    for c in sorted_items:
        cat = c.category.strip()
        meets_cutoff = c.marks >= open_cutoff
        is_reserved = cat.upper() in {"OBC", "SC", "ST", "EWS"}

        if not meets_cutoff:
            if is_reserved:
                pool = f"Reserved ({cat}) Consideration Pool"
                en = (
                    f"{c.name} ({cat}, {c.marks:g}) scored below the illustrative open cutoff ({open_cutoff:g}) "
                    f"and is considered within the {cat} reserved merit pool if meeting category cutoffs."
                )
                hi = (
                    f"{c.name} ({cat}, {c.marks:g}) के अंक ओपन कटऑफ ({open_cutoff:g}) से कम हैं, "
                    f"अतः श्रेणी कटऑफ के अनुसार {cat} आरक्षित वर्ग में विचार किया जाएगा।"
                )
            else:
                pool = "Below Open Cutoff"
                en = f"{c.name} (General, {c.marks:g}) is below the illustrative open cutoff ({open_cutoff:g})."
                hi = f"{c.name} (सामान्य, {c.marks:g}) ओपन कटऑफ ({open_cutoff:g}) से कम हैं।"
        elif not is_reserved:
            if open_filled < open_vacancies:
                open_filled += 1
                pool = "Open / Unreserved Merit"
                en = f"{c.name} (General, {c.marks:g}) meets the open standard and takes an open/unreserved seat."
                hi = f"{c.name} (सामान्य, {c.marks:g}) ओपन मेरिट मानक पूरा करते हैं और अनारक्षित सीट पर चयनित होते हैं।"
            else:
                pool = "Open Merit Waitlist (Vacancies Filled)"
                en = f"{c.name} meets the cutoff, though illustrative open seats ({open_vacancies}) are already filled by higher marks."
                hi = f"{c.name} कटऑफ पूरा करते हैं, लेकिन उच्च अंकों के कारण {open_vacancies} उदाहरणात्मक ओपन सीटें भर चुकी हैं।"
        else:
            if c.used_relaxation and c.relaxation_type == "age_or_qualifying_marks":
                pool = "Conditional / Rule-Dependent (Relaxation Used)"
                en = (
                    f"{c.name} ({cat}, {c.marks:g}) meets the open cutoff ({open_cutoff:g}) but availed an age/marks relaxation. "
                    "Eligibility for open migration depends on applicable service rules and judicial precedent (not an automatic universal bar across all concessions)."
                )
                hi = (
                    f"{c.name} ({cat}, {c.marks:g}) ओपन कटऑफ ({open_cutoff:g}) से ऊपर हैं, परंतु आयु/अंक छूट का लाभ लिया है। "
                    "ओपन माइग्रेशन की पात्रता लागू नियमों व न्यायिक व्याख्या पर निर्भर करती है।"
                )
            elif open_filled < open_vacancies:
                open_filled += 1
                mrc_count += 1
                freed_by_category[cat] = freed_by_category.get(cat, 0) + 1
                pool = "Open / Unreserved Merit (MRC)"
                relax_note_en = (
                    " (fee concession only generally does not alter merit comparison)"
                    if c.used_relaxation and c.relaxation_type == "fee_only"
                    else ""
                )
                en = (
                    f"{c.name} ({cat}, {c.marks:g}) qualifies against the open standard ({open_cutoff:g}) as an MRC candidate{relax_note_en}, "
                    f"occupying an open vacancy so the {cat} reserved quota seat remains available for the next {cat} candidate."
                )
                hi = (
                    f"{c.name} ({cat}, {c.marks:g}) मेधावी आरक्षित वर्ग (MRC) के रूप में ओपन कटऑफ ({open_cutoff:g}) पर योग्य हैं, "
                    f"जिससे {cat} आरक्षित कोटा सीट अगले योग्य {cat} अभ्यर्थी के लिए उपलब्ध रहती है।"
                )
            else:
                pool = f"Reserved ({cat}) Pool (Open Seats Filled)"
                en = (
                    f"{c.name} ({cat}, {c.marks:g}) exceeds open cutoff ({open_cutoff:g}), but illustrative open seats ({open_vacancies}) "
                    f"are filled by higher-scoring candidates; considered in {cat} quota."
                )
                hi = (
                    f"{c.name} ({cat}, {c.marks:g}) ओपन कटऑफ ({open_cutoff:g}) से ऊपर हैं, किंतु उच्च अंकों से {open_vacancies} ओपन सीटें भरने के कारण {cat} कोटे में विचार होगा।"
                )

        results.append(
            SimulatedCandidateResult(
                name=c.name,
                category=cat,
                marks=c.marks,
                meets_open_cutoff=meets_cutoff,
                used_relaxation=c.used_relaxation,
                relaxation_type=c.relaxation_type,
                allocation_pool=pool,
                explanation_en=en,
                explanation_hi=hi,
            )
        )

    if freed_by_category:
        parts_en = [f"{cnt} {cat} seat(s)" for cat, cnt in freed_by_category.items()]
        freed_en = (
            f"Because {mrc_count} eligible MRC candidate(s) qualified in the open merit pool, "
            + ", ".join(parts_en)
            + " in the reserved quota remain available for subsequent eligible candidates in those categories (subject to applicable horizontal reservation & statutory rules)."
        )
        freed_hi = (
            f"चूंकि {mrc_count} योग्य MRC अभ्यर्थी ओपन मेरिट में चयनित हुए हैं, अतः "
            + ", ".join(parts_en)
            + " संबंधित आरक्षित वर्ग के अगले योग्य अभ्यर्थियों के लिए उपलब्ध रहते हैं (क्षैतिज आरक्षण एवं लागू नियमों के अधीन)।"
        )
    else:
        freed_en = "No MRC candidates migrated to open seats in this illustrative run."
        freed_hi = "इस उदाहरणात्मक स्थिति में कोई MRC अभ्यर्थी ओपन सीट पर माइग्रेट नहीं हुआ।"

    return SimulationOutput(
        open_cutoff=open_cutoff,
        open_vacancies=open_vacancies,
        results=results,
        open_filled=open_filled,
        mrc_migrated_count=mrc_count,
        reserved_vacancies_freed_note_en=freed_en,
        reserved_vacancies_freed_note_hi=freed_hi,
        summary_counts=freed_by_category,
    )
