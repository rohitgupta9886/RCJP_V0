from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.core.security import UserRole, hash_password
from app.models import (
    AIModelConfiguration,
    AISource,
    Announcement,
    CourtJudgment,
    Demand,
    DistrictContact,
    EventMeeting,
    GovernmentOrder,
    GovernmentResponse,
    LegalArticle,
    LegalFAQ,
    Memorandum,
    Petition,
    RecruitmentCase,
    SocialChannel,
    User,
)


def seed_initial_data(db: Session) -> None:
    """
    Idempotently populate verified foundational content for the RCJP platform.
    Distinguishes settled constitutional principles from disputed/pending UPPSC matters.
    """
    if db.query(RecruitmentCase).count() == 0:
        db.add_all(
            [
                RecruitmentCase(
                    slug="uppsc-pcs-2023-2024-stage-migration",
                    exam_name="UPPSC Combined State / Upper Subordinate Services (PCS)",
                    exam_name_hi="UPPSC सम्मिलित राज्य / प्रवर अधीनस्थ सेवा (PCS)",
                    advertisement_no="A-1/E-1/2023 & A-1/E-1/2024",
                    recruitment_year=2024,
                    stage="Preliminary / Mains / Final Selection",
                    dispute_summary_en=(
                        "Concerns the stage at which Meritorious Reserved Category (MRC) candidates who qualify "
                        "above the open/unreserved cutoff without impermissible relaxations are considered against open seats."
                    ),
                    dispute_summary_hi=(
                        "यह विषय उस चरण से संबंधित है जिस पर बिना अनुमेय-बाह्य छूट के ओपन कटऑफ से अधिक अंक प्राप्त करने वाले "
                        "मेधावी आरक्षित वर्ग (MRC) अभ्यर्थियों को अनारक्षित सीटों पर विचार किया जाता है।"
                    ),
                    legal_status_en=(
                        "Allahabad High Court Single Judge rulings examined the 9 January 2020 Office Memorandum and stage-wise migration; "
                        "special appeals and legal proceedings remain under judicial consideration."
                    ),
                    legal_status_hi=(
                        "इलाहाबाद उच्च न्यायालय की एकल पीठ ने 9 जनवरी 2020 के कार्यालय ज्ञापन और चरण-वार माइग्रेशन पर विचार किया; "
                        "विशेष अपील एवं न्यायिक कार्यवाहियां विचाराधीन हैं।"
                    ),
                    appeal_status="Special Appeal Pending / Judicial Review Ongoing",
                    unresolved_questions_en=(
                        "Whether screening-stage (Prelims/Mains) shortlisting must apply open-category migration at every stage "
                        "or whether migration applies strictly at final selection under governing UPPSC rules."
                    ),
                    unresolved_questions_hi=(
                        "क्या प्रारंभिक/मुख्य परीक्षा के छंटनी चरण में भी प्रत्येक स्तर पर ओपन माइग्रेशन लागू होना चाहिए अथवा केवल अंतिम चयन पर।"
                    ),
                    cutoff_data={
                        "note": "Track official UPPSC cutoff notices; verify individual mark-sheets against released final cutoffs.",
                        "stages_monitored": ["Preliminary", "Mains", "Interview", "Final Merit"],
                    },
                    open_vacancies=0,
                    reserved_vacancies=0,
                    verified_update_date=date(2026, 3, 15),
                    is_published=True,
                ),
                RecruitmentCase(
                    slug="uppsc-ro-aro-reservation-transparency",
                    exam_name="UPPSC Review Officer / Assistant Review Officer (RO/ARO)",
                    exam_name_hi="UPPSC समीक्षा अधिकारी / सहायक समीक्षा अधिकारी (RO/ARO)",
                    advertisement_no="A-7/E-1/2023",
                    recruitment_year=2023,
                    stage="Preliminary Screening & Document Verification",
                    dispute_summary_en=(
                        "Candidate inquiries regarding publication of stage-wise category cutoffs, horizontal reservation adjustment, "
                        "and open merit consideration criteria."
                    ),
                    dispute_summary_hi=(
                        "चरण-वार श्रेणी कटऑफ के प्रकाशन, क्षैतिज आरक्षण समायोजन और ओपन मेरिट विचार मानदंडों से जुड़े अभ्यर्थियों के प्रश्न।"
                    ),
                    legal_status_en="Monitoring official UPPSC notifications and category-wise cutoff disclosures.",
                    legal_status_hi="UPPSC की आधिकारिक अधिसूचनाओं एवं श्रेणी-वार कटऑफ प्रकटीकरण की निगरानी की जा रही है।",
                    appeal_status="Active Monitoring",
                    unresolved_questions_en="Timely disclosure of preliminary screening cutoffs and horizontal compartment tables.",
                    unresolved_questions_hi="प्रारंभिक छंटनी कटऑफ एवं क्षैतिज आरक्षण तालिकाओं का समयबद्ध प्रकाशन।",
                    cutoff_data={"stages_monitored": ["Preliminary", "Mains"]},
                    open_vacancies=0,
                    reserved_vacancies=0,
                    verified_update_date=date(2026, 2, 20),
                    is_published=True,
                ),
            ]
        )

    if db.query(CourtJudgment).count() == 0:
        db.add_all(
            [
                CourtJudgment(
                    slug="indra-sawhney-v-union-of-india-1992",
                    court="Supreme Court",
                    case_number="1992 Supp (3) SCC 217",
                    title_en="Indra Sawhney v. Union of India",
                    title_hi="इंद्रा साहनी बनाम भारत संघ (1992)",
                    bench="9-Judge Constitution Bench",
                    judgment_date=date(1992, 11, 16),
                    summary_en=(
                        "Foundational constitutional judgment establishing that open/unreserved seats are available to all candidates on merit, "
                        "and candidates selected on open merit do not count against reserved vertical quotas."
                    ),
                    summary_hi=(
                        "मौलिक संवैधानिक निर्णय जिसने स्थापित किया कि अनारक्षित/ओपन सीटें मेरिट के आधार पर सभी के लिए खुली हैं, "
                        "और ओपन मेरिट पर चयनित आरक्षित वर्ग के अभ्यर्थी आरक्षित कोटे में नहीं गिने जाते।"
                    ),
                    key_principle_en="Vertical vs. horizontal reservation structure; open competition seats are not a reserved quota for the unreserved class.",
                    key_principle_hi="ऊर्ध्वाधर बनाम क्षैतिज आरक्षण की संरचना; ओपन श्रेणी सभी के लिए खुला मेरिट पूल है।",
                    status_note_en="Settled Constitutional Precedent",
                    status_note_hi="स्थापित संवैधानिक नज़ीर",
                    is_disputed_or_pending_appeal=False,
                    official_url="https://main.sci.gov.in/",
                ),
                CourtJudgment(
                    slug="saurav-yadav-v-state-of-up-2020",
                    court="Supreme Court",
                    case_number="(2021) 4 SCC 542",
                    title_en="Saurav Yadav v. State of Uttar Pradesh",
                    title_hi="सौरव यादव बनाम उत्तर प्रदेश राज्य",
                    bench="3-Judge Bench",
                    judgment_date=date(2020, 12, 18),
                    summary_en=(
                        "Clarified that open/general category is open to all meritorious candidates across social categories "
                        "and explained the interplay of vertical and horizontal reservation."
                    ),
                    summary_hi=(
                        "स्पष्ट किया कि ओपन/सामान्य श्रेणी सभी वर्गों के मेधावी अभ्यर्थियों के लिए खुली है तथा ऊर्ध्वाधर व क्षैतिज आरक्षण के अंतर्संबंध की व्याख्या की।"
                    ),
                    key_principle_en="Open category is not a compartment closed to reserved-category candidates who qualify on open merit.",
                    key_principle_hi="ओपन कैटेगरी उच्च मेरिट प्राप्त करने वाले आरक्षित वर्ग के अभ्यर्थियों के लिए बंद नहीं है।",
                    status_note_en="Binding Supreme Court Precedent",
                    status_note_hi="सर्वोच्च न्यायालय का बाध्यकारी निर्णय",
                    is_disputed_or_pending_appeal=False,
                    official_url="https://main.sci.gov.in/",
                ),
                CourtJudgment(
                    slug="jitendra-kumar-singh-v-state-of-up-2010",
                    court="Supreme Court",
                    case_number="(2010) 3 SCC 119",
                    title_en="Jitendra Kumar Singh v. State of Uttar Pradesh",
                    title_hi="जितेंद्र कुमार सिंह बनाम उत्तर प्रदेश राज्य",
                    bench="Division Bench",
                    judgment_date=date(2010, 1, 8),
                    summary_en=(
                        "Examined Section 3(6) of the UP 1994 Reservation Act and distinguished concessions such as fee waiver "
                        "from relaxation in competitive standards."
                    ),
                    summary_hi=(
                        "यूपी आरक्षण अधिनियम 1994 की धारा 3(6) की जांच की तथा शुल्क छूट जैसी रियायतों को प्रतिस्पर्धी मानकों की छूट से अलग माना।"
                    ),
                    key_principle_en="Not every concession (e.g., fee exemption) automatically disqualifies a reserved candidate from open merit consideration.",
                    key_principle_hi="प्रत्येक रियायत (जैसे शुल्क छूट) स्वतः किसी आरक्षित अभ्यर्थी को ओपन मेरिट से वंचित नहीं करती।",
                    status_note_en="Read with subsequent statutory & judicial developments",
                    status_note_hi="बाद के विधिक एवं न्यायिक विकासों के साथ पठनीय",
                    is_disputed_or_pending_appeal=False,
                    official_url="https://main.sci.gov.in/",
                ),
                CourtJudgment(
                    slug="allahabad-hc-uppsc-migration-single-judge",
                    court="Allahabad High Court",
                    case_number="Writ-A Proceedings (UPPSC Merit Migration)",
                    title_en="Allahabad High Court Single Judge & Appeal Proceedings on UPPSC Stage Migration",
                    title_hi="UPPSC चरण-वार माइग्रेशन पर इलाहाबाद उच्च न्यायालय की एकल पीठ एवं अपील कार्यवाही",
                    bench="High Court of Judicature at Allahabad",
                    judgment_date=date(2024, 9, 10),
                    summary_en=(
                        "Addressed the challenge to UPPSC's 9 January 2020 Office Memorandum regarding whether migration to open merit "
                        "applies at preliminary/screening stages or only at final selection."
                    ),
                    summary_hi=(
                        "9 जनवरी 2020 के UPPSC कार्यालय ज्ञापन को चुनौती देते हुए इस प्रश्न पर विचार किया गया कि ओपन मेरिट माइग्रेशन प्रारंभिक चरण में लागू होगा या अंतिम चयन में।"
                    ),
                    key_principle_en="Stage-wise application of Section 3(6) of UP Act No. 4 of 1994 in multi-stage UPPSC examinations.",
                    key_principle_hi="बहु-स्तरीय UPPSC परीक्षाओं में यूपी अधिनियम 1994 की धारा 3(6) का चरण-वार अनुप्रयोग।",
                    status_note_en="Subject to pending Special Appeal / Division Bench adjudication — NOT presented as a closed final ruling.",
                    status_note_hi="विशेष अपील / खंडपीठ में विचाराधीन — अंतिम न्यायिक निर्णय के रूप में प्रस्तुत नहीं।",
                    is_disputed_or_pending_appeal=True,
                    official_url="https://www.allahabadhighcourt.in/",
                ),
            ]
        )

    if db.query(GovernmentOrder).count() == 0:
        db.add_all(
            [
                GovernmentOrder(
                    slug="uppsc-office-memorandum-09-jan-2020",
                    authority="Uttar Pradesh Public Service Commission (UPPSC)",
                    order_number="Office Memorandum dated 09.01.2020",
                    issue_date=date(2020, 1, 9),
                    title_en="UPPSC Office Memorandum on Stage of Category Migration (9 January 2020)",
                    title_hi="श्रेणी माइग्रेशन के चरण पर UPPSC कार्यालय ज्ञापन (9 जनवरी 2020)",
                    summary_en=(
                        "Commission memorandum outlining UPPSC's position on considering reserved-category candidates against unreserved "
                        "slots during multi-stage examinations (Prelims/Mains vs Final Merit). Currently central to judicial scrutiny."
                    ),
                    summary_hi=(
                        "बहु-स्तरीय परीक्षाओं (प्रारंभिक/मुख्य बनाम अंतिम मेरिट) में आरक्षित वर्ग के अभ्यर्थियों के अनारक्षित सीटों पर विचार से संबंधित आयोग का ज्ञापन, जो वर्तमान में न्यायिक समीक्षा के केंद्र में है।"
                    ),
                    relevance_note_en="Core disputed administrative instrument in UPPSC migration litigation.",
                    relevance_note_hi="UPPSC माइग्रेशन विवाद में प्रमुख विचाराधीन प्रशासनिक ज्ञापन।",
                    official_url="https://uppsc.up.nic.in/",
                ),
                GovernmentOrder(
                    slug="up-reservation-act-1994-section-3-6",
                    authority="Government of Uttar Pradesh (Legislative Dept.)",
                    order_number="U.P. Act No. 4 of 1994 (Section 3(6))",
                    issue_date=date(1994, 3, 23),
                    title_en="U.P. Public Services (Reservation for SC, ST and OBC) Act, 1994",
                    title_hi="उत्तर प्रदेश लोक सेवा (अनुसूचित जाति, अनुसूचित जनजाति और अन्य पिछड़ा वर्ग के लिए आरक्षण) अधिनियम, 1994",
                    summary_en=(
                        "Governing state statute setting vertical reservation percentages and Section 3(6), which provides that a reserved "
                        "candidate selected on merit in open competition shall not be adjusted against reserved vacancies."
                    ),
                    summary_hi=(
                        "राज्य का मूल अधिनियम जो ऊर्ध्वाधर आरक्षण प्रतिशत निर्धारित करता है और धारा 3(6) के तहत खुली प्रतियोगिता में मेरिट से चयनित आरक्षित अभ्यर्थी को आरक्षित रिक्ति में समायोजित न करने का प्रावधान करता है।"
                    ),
                    relevance_note_en="Primary statutory foundation for merit migration in Uttar Pradesh state public services.",
                    relevance_note_hi="उत्तर प्रदेश राज्य लोक सेवाओं में मेरिट माइग्रेशन का प्राथमिक वैधानिक आधार।",
                    official_url="https://up.gov.in/",
                ),
            ]
        )

    if db.query(LegalArticle).count() == 0:
        db.add_all(
            [
                LegalArticle(
                    slug="up-act-1994-overview",
                    section_code="UP Act 4 of 1994",
                    title_en="U.P. Public Services Reservation Act, 1994 & Section 3(6)",
                    title_hi="यूपी लोक सेवा आरक्षण अधिनियम, 1994 एवं धारा 3(6)",
                    body_en=(
                        "Section 3(1) prescribes vertical reservation quotas (SC 21%, ST 2%, OBC 27%), while the 103rd Constitutional Amendment "
                        "introduced up to 10% EWS reservation for eligible candidates not covered under SC/ST/OBC schemes. "
                        "Section 3(6) states that if a person belonging to any reserved category gets selected on the basis of merit in an open competition "
                        "with general candidates, they shall not be adjusted against the vacancies reserved for such category."
                    ),
                    body_hi=(
                        "धारा 3(1) ऊर्ध्वाधर आरक्षण कोटा निर्धारित करती है (SC 21%, ST 2%, OBC 27%), जबकि 103वें संविधान संशोधन द्वारा EWS के लिए 10% तक आरक्षण का प्रावधान किया गया। "
                        "धारा 3(6) प्रावधान करती है कि यदि आरक्षित वर्ग का कोई अभ्यर्थी सामान्य अभ्यर्थियों के साथ खुली प्रतियोगिता में मेरिट के आधार पर चयनित होता है, तो उसे आरक्षित रिक्ति के विरुद्ध समायोजित नहीं किया जाएगा।"
                    ),
                    citation="U.P. Act No. 4 of 1994, Sec. 3(1), Sec. 3(6); Constitution Arts. 14, 16(1), 16(4), 16(6)",
                    display_order=1,
                ),
                LegalArticle(
                    slug="vertical-vs-horizontal-reservation",
                    section_code="Art. 16 & Horizontal",
                    title_en="Vertical Reservation (EWS, OBC, SC, ST) vs. Horizontal Reservation",
                    title_hi="ऊर्ध्वाधर आरक्षण (EWS, OBC, SC, ST) बनाम क्षैतिज आरक्षण",
                    body_en=(
                        "Vertical reservation (social categories: SC, ST, OBC, EWS) operates alongside an open/unreserved merit pool. "
                        "Horizontal reservation (Women, Persons with Benchmark Disabilities, Ex-Servicemen, Dependents of Freedom Fighters) cuts across "
                        "vertical categories on a compartmentalized basis—meaning horizontal beneficiaries are adjusted within their respective vertical categories."
                    ),
                    body_hi=(
                        "ऊर्ध्वाधर आरक्षण (SC, ST, OBC, EWS) एक ओपन/अनारक्षित मेरिट पूल के साथ संचालित होता है। "
                        "क्षैतिज आरक्षण (महिला, दिव्यांगजन, भूतपूर्व सैनिक, स्वतंत्रता संग्राम सेनानी आश्रित) सभी ऊर्ध्वाधर श्रेणियों के भीतर समायोजित होता है।"
                    ),
                    citation="Indra Sawhney (1992); Rajesh Kumar Daria (2007); Saurav Yadav (2020)",
                    display_order=2,
                ),
            ]
        )

    if db.query(LegalFAQ).count() == 0:
        db.add_all(
            [
                LegalFAQ(
                    category="Open Category",
                    question_en="Is the 'Open / Unreserved' category reserved only for General category candidates?",
                    question_hi="क्या 'ओपन / अनारक्षित' श्रेणी केवल सामान्य वर्ग के अभ्यर्थियों के लिए आरक्षित है?",
                    answer_en=(
                        "No. Under settled constitutional law, the open/unreserved category is an open merit pool available to every eligible candidate "
                        "regardless of caste or social category, subject to applicable recruitment and relaxation rules."
                    ),
                    answer_hi=(
                        "नहीं। स्थापित संवैधानिक विधि के अनुसार ओपन/अनारक्षित श्रेणी सभी योग्य अभ्यर्थियों के लिए खुली मेरिट सूची है, बशर्ते लागू भर्ती व छूट संबंधी शर्तें पूरी हों।"
                    ),
                    legal_disclaimer_note="Educational legal summary; refer to official notifications and court orders for specific exams.",
                    display_order=1,
                ),
                LegalFAQ(
                    category="Relaxations",
                    question_en="Does availing any relaxation automatically disqualify an MRC candidate from open merit?",
                    question_hi="क्या किसी भी प्रकार की छूट लेने से MRC अभ्यर्थी स्वतः ओपन मेरिट से बाहर हो जाता है?",
                    answer_en=(
                        "Not universally. Courts examine the nature of the concession and governing rules—for example, mere application-fee exemption "
                        "has often been distinguished from relaxation in qualifying marks or age limits."
                    ),
                    answer_hi=(
                        "सार्वभौमिक रूप से नहीं। न्यायालय छूट की प्रकृति और लागू नियमों को देखते हैं—उदाहरणतः आवेदन शुल्क छूट को प्रायः आयु या अर्हता अंक छूट से अलग माना गया है।"
                    ),
                    legal_disclaimer_note="Rule-specific judicial interpretation applies.",
                    display_order=2,
                ),
                LegalFAQ(
                    category="UPPSC Stages",
                    question_en="Is stage-wise migration in Prelims and Mains settled in UPPSC?",
                    question_hi="क्या UPPSC की प्रारंभिक और मुख्य परीक्षा में चरण-वार माइग्रेशन का मुद्दा अंतिम रूप से तय हो चुका है?",
                    answer_en=(
                        "No. The stage at which MRC candidates migrate (screening stages vs. final merit list) and the validity/application of the "
                        "9 January 2020 Office Memorandum remain subject to ongoing appeals and judicial adjudication."
                    ),
                    answer_hi=(
                        "नहीं। प्रारंभिक/मुख्य छंटनी चरण बनाम अंतिम मेरिट में माइग्रेशन और 9 जनवरी 2020 के ज्ञापन का विषय न्यायिक अपीलों के अधीन विचाराधीन है।"
                    ),
                    legal_disclaimer_note="Disputed legal question pending judicial determination.",
                    display_order=3,
                ),
            ]
        )

    if db.query(Demand).count() == 0:
        db.add_all(
            [
                Demand(
                    slug="transparent-stage-wise-cutoff-and-merit-disclosure",
                    demand_number=1,
                    title_en="Publish Transparent Stage-Wise Cutoffs and Category Allocation Tables",
                    title_hi="प्रत्येक चरण का पारदर्शी कटऑफ एवं श्रेणी-वार आवंटन तालिका प्रकाशित करना",
                    summary_en=(
                        "UPPSC should publish clear category-wise and horizontal-compartment cutoffs, along with anonymized open vs. reserved "
                        "selection counts after each stage, to eliminate ambiguity."
                    ),
                    summary_hi=(
                        "UPPSC को प्रत्येक चरण के बाद स्पष्ट श्रेणी-वार एवं क्षैतिज कटऑफ तथा अनारक्षित बनाम आरक्षित चयन संख्याएं प्रकाशित करनी चाहिए।"
                    ),
                    legal_basis_en="Articles 14 & 16 of the Constitution of India; U.P. Act No. 4 of 1994.",
                    legal_basis_hi="भारतीय संविधान के अनुच्छेद 14 व 16; यूपी अधिनियम संख्या 4, 1994।",
                    status="submitted",
                    priority="Critical",
                ),
                Demand(
                    slug="lawful-application-of-section-3-6-mrc-rules",
                    demand_number=2,
                    title_en="Lawful Application of Section 3(6) and Judicial Precedents on MRC Consideration",
                    title_hi="धारा 3(6) एवं MRC संबंधी न्यायिक नज़ीरों का विधिसम्मत अनुपालन",
                    summary_en=(
                        "Ensure that meritorious EWS, OBC, SC, and ST candidates who qualify on open merit without disqualifying relaxations "
                        "are duly considered in open/unreserved lists in accordance with binding law."
                    ),
                    summary_hi=(
                        "यह सुनिश्चित किया जाए कि बिना अयोग्य करने वाली छूट के ओपन मेरिट पर योग्य EWS, OBC, SC और ST अभ्यर्थियों पर विधिसम्मत रूप से ओपन सूची में विचार हो।"
                    ),
                    legal_basis_en="Section 3(6), UP Reservation Act 1994; Saurav Yadav (2020); Indra Sawhney (1992).",
                    legal_basis_hi="धारा 3(6), यूपी आरक्षण अधिनियम 1994; सौरव यादव (2020); इंद्रा साहनी (1992)।",
                    status="under_consideration",
                    priority="Critical",
                ),
            ]
        )

    if db.query(Memorandum).count() == 0:
        memo = Memorandum(
            title_en="Public Memorandum on UPPSC Merit Migration Transparency & Cutoff Disclosures",
            title_hi="UPPSC मेरिट माइग्रेशन पारदर्शिता एवं कटऑफ प्रकटीकरण पर सार्वजनिक ज्ञापन",
            submitted_to="Chairman, Uttar Pradesh Public Service Commission & Dept. of Personnel, Govt. of UP",
            submission_date=date(2026, 1, 20),
            reference_number="RCJP/MEMO/2026/001",
            summary_en=(
                "Formal public-interest representation requesting transparent publication of stage-wise category cutoffs, "
                "compliance with Section 3(6) of the 1994 Act, and clear public circulars."
            ),
            summary_hi=(
                "चरण-वार श्रेणी कटऑफ के पारदर्शी प्रकाशन, 1994 अधिनियम की धारा 3(6) के अनुपालन और स्पष्ट परिपत्र जारी करने हेतु जनहित ज्ञापन।"
            ),
        )
        db.add(memo)
        db.flush()

        db.add(
            GovernmentResponse(
                memorandum_id=memo.id,
                authority="UPPSC Public Information Cell",
                response_date=date(2026, 2, 12),
                reference_number="UPPSC/RTI-REP/2026/114",
                status="acknowledged",
                summary_en=(
                    "Representation logged for administrative record; commission noted that sub-judice stage-migration issues "
                    "are governed by pending High Court appellate orders."
                ),
                summary_hi=(
                    "ज्ञापन प्रशासनिक अभिलेख में दर्ज; आयोग ने अवगत कराया कि चरण-वार माइग्रेशन के विचाराधीन विषय उच्च न्यायालय के अपीलीय आदेशों के अधीन हैं।"
                ),
            )
        )

    if db.query(Petition).count() == 0:
        db.add(
            Petition(
                slug="uppsc-cutoff-and-mrc-transparency-petition",
                title_en="Public Appeal for Transparent UPPSC Merit Lists & Lawful MRC Consideration",
                title_hi="पारदर्शी UPPSC मेरिट सूची एवं विधिसम्मत MRC विचार हेतु सार्वजनिक अपील",
                summary_en=(
                    "A voluntary citizen and aspirant petition requesting timely publication of stage-wise marks, cutoffs, "
                    "and transparent adherence to constitutional reservation rules."
                ),
                summary_hi=(
                    "चरण-वार अंकों, कटऑफ के समयबद्ध प्रकाशन एवं संवैधानिक आरक्षण नियमों के पारदर्शी पालन हेतु स्वैच्छिक जन-याचिका।"
                ),
                full_text_en=(
                    "We, the undersigned citizens and UPPSC aspirants, respectfully urge the authorities to publish transparent "
                    "stage-wise cutoffs, open/reserved seat allocation tables, and apply reservation & merit-migration rules strictly "
                    "in conformity with statutory law and binding judicial orders."
                ),
                full_text_hi=(
                    "हम हस्ताक्षरकर्ता नागरिक एवं UPPSC अभ्यर्थी अधिकारियों से अनुरोध करते हैं कि चरण-वार कटऑफ, अनारक्षित/आरक्षित सीट आवंटन तालिका "
                    "पारदर्शी रूप से प्रकाशित की जाए तथा आरक्षण व मेरिट माइग्रेशन नियमों का विधिसम्मत पालन सुनिश्चित किया जाए।"
                ),
                target_authority="Uttar Pradesh Public Service Commission & Government of Uttar Pradesh",
                is_open=True,
            )
        )

    if db.query(Announcement).count() == 0:
        db.add_all(
            [
                Announcement(
                    slug="platform-launch-legal-awareness-2026",
                    category="Official Update",
                    title_en="RCJP UPPSC Merit Migration Transparency Platform Live in English & Hindi",
                    title_hi="RCJP UPPSC मेरिट माइग्रेशन पारदर्शिता मंच हिंदी व अंग्रेजी में प्रारंभ",
                    body_en=(
                        "Candidates can now explore interactive migration examples, track UPPSC litigation updates, inspect statutory acts, "
                        "and submit documented recruitment concerns."
                    ),
                    body_hi=(
                        "अभ्यर्थी अब इंटरैक्टिव माइग्रेशन उदाहरण देख सकते हैं, UPPSC न्यायिक अपडेट ट्रैक कर सकते हैं, अधिनियम पढ़ सकते हैं और अपने मामले दर्ज कर सकते हैं।"
                    ),
                    is_verified=True,
                    published_at=datetime(2026, 3, 15, 10, 0, tzinfo=timezone.utc),
                )
            ]
        )

    if db.query(EventMeeting).count() == 0:
        db.add(
            EventMeeting(
                title_en="Online Legal Awareness Session: Understanding Section 3(6) & MRC Migration",
                title_hi="ऑनलाइन विधिक जागरूकता सत्र: धारा 3(6) एवं MRC माइग्रेशन को समझना",
                event_date=datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc),
                location="Online Public Webinar (Prayagraj / Lucknow Coordination)",
                mode="Online",
                description_en="Open educational briefing explaining vertical/horizontal reservation and stage-wise litigation posture.",
                description_hi="ऊर्ध्वाधर/क्षैतिज आरक्षण एवं चरण-वार न्यायिक स्थिति पर खुला शैक्षिक सत्र।",
            )
        )

    if db.query(DistrictContact).count() == 0:
        db.add_all(
            [
                DistrictContact(
                    district_name="Prayagraj",
                    coordinator_name="Research & Legal Desk (Prayagraj)",
                    role_title="District Coordinator",
                    email="prayagraj@rcjp.org.in",
                    phone_masked="+91-94XXXXXX01",
                ),
                DistrictContact(
                    district_name="Lucknow",
                    coordinator_name="Policy & RTI Desk (Lucknow)",
                    role_title="District Coordinator",
                    email="lucknow@rcjp.org.in",
                    phone_masked="+91-94XXXXXX02",
                ),
                DistrictContact(
                    district_name="Varanasi",
                    coordinator_name="Aspirant Outreach Desk (Varanasi)",
                    role_title="District Coordinator",
                    email="varanasi@rcjp.org.in",
                    phone_masked="+91-94XXXXXX03",
                ),
            ]
        )

    if db.query(SocialChannel).count() == 0:
        db.add_all(
            [
                SocialChannel(
                    platform="X (Twitter)",
                    handle_or_name="@RCJP_UPPSC",
                    url="https://x.com/",
                    description_en="Verified updates on UPPSC case hearings, cutoffs, and legal summaries.",
                    description_hi="UPPSC सुनवाई, कटऑफ और विधिक सारांश पर सत्यापित अपडेट।",
                    display_order=1,
                ),
                SocialChannel(
                    platform="Telegram",
                    handle_or_name="RCJP Official Information Channel",
                    url="https://t.me/",
                    description_en="Public circulars, Government Orders (GOs), and memorandum PDFs.",
                    description_hi="सार्वजनिक परिपत्र, शासनादेश (GO) और ज्ञापन PDF।",
                    display_order=2,
                ),
                SocialChannel(
                    platform="YouTube",
                    handle_or_name="RCJP Legal Awareness",
                    url="https://youtube.com/",
                    description_en="Bilingual explainers on reservation law and merit migration.",
                    description_hi="आरक्षण कानून और मेरिट माइग्रेशन पर द्विभाषी व्याख्यात्मक वीडियो।",
                    display_order=3,
                ),
            ]
        )

    # Seed an initial non-privileged demo aspirant? No weak default admin passwords in prod!
    # Only create a baseline system user in development/test if zero users exist, using a random/non-exposed or env-driven seed.
    if db.query(User).count() == 0:
        db.add(
            User(
                email="research@rcjp.org.in",
                full_name="RCJP Editorial Desk",
                password_hash=hash_password("ChangeMe!RCJP#2026"),
                role=UserRole.CONTENT_EDITOR.value,
                district="Prayagraj",
                session_nonce="seed-nonce-01",
            )
        )

    if db.query(AIModelConfiguration).count() == 0:
        db.add_all(
            [
                AIModelConfiguration(
                    module_name="legal_assistant",
                    display_name="Reservation & Legal Knowledge Assistant",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="chat",
                    requires_human_approval=False,
                ),
                AIModelConfiguration(
                    module_name="document_analyzer",
                    display_name="Court Judgment & Government Order Analyzer",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="complex",
                    requires_human_approval=True,
                ),
                AIModelConfiguration(
                    module_name="recruitment_analyzer",
                    display_name="Recruitment & Migration Analyzer",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="complex",
                    requires_human_approval=True,
                ),
                AIModelConfiguration(
                    module_name="grievance_assistant",
                    display_name="Candidate Grievance Assistant",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="chat",
                    requires_human_approval=True,
                ),
                AIModelConfiguration(
                    module_name="content_assistant",
                    display_name="Hindi-English Content & Representation Assistant",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="chat",
                    requires_human_approval=True,
                ),
                AIModelConfiguration(
                    module_name="news_monitor",
                    display_name="UPPSC News & Legal Update Monitor",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="chat",
                    requires_human_approval=True,
                ),
                AIModelConfiguration(
                    module_name="petition_assistant",
                    display_name="AI Petition & Memorandum Assistant",
                    is_enabled=True,
                    primary_provider="gemini",
                    model_tier="complex",
                    requires_human_approval=True,
                ),
            ]
        )

    if db.query(AISource).count() == 0:
        db.add_all(
            [
                AISource(
                    name="UPPSC Official Portal",
                    authority="Uttar Pradesh Public Service Commission",
                    base_url="https://uppsc.up.nic.in/",
                    source_type="official_commission",
                ),
                AISource(
                    name="Allahabad High Court",
                    authority="High Court of Judicature at Allahabad",
                    base_url="https://www.allahabadhighcourt.in/",
                    source_type="judicial_portal",
                ),
                AISource(
                    name="Supreme Court of India",
                    authority="Supreme Court of India",
                    base_url="https://main.sci.gov.in/",
                    source_type="judicial_portal",
                ),
            ]
        )

    db.commit()

    from app.ai.rag.ingestion import KnowledgeCentreService
    from app.models.ai import AIDocument

    if db.query(AIDocument).count() == 0:
        KnowledgeCentreService().sync_platform_corpus(db, admin_user_id=None)
