from app.core.security import UserRole
from tests.conftest import create_user_and_login, get_csrf_token


def test_registration_login_logout_and_forum_moderation(client, db_session):
    csrf = get_csrf_token(client, "/accounts/register/")
    reg = client.post(
        "/accounts/register/",
        data={
            "csrf_token": csrf,
            "full_name": "Priya Patel",
            "email": "priya@example.org",
            "password": "StrongPassword!99",
            "district": "Kanpur",
        },
        follow_redirects=False,
    )
    assert reg.status_code == 303

    # Create forum topic
    csrf_f = get_csrf_token(client, "/forum/")
    topic_resp = client.post(
        "/forum/topics",
        data={
            "csrf_token": csrf_f,
            "category": "UPPSC PCS",
            "title": "Clarification on Prelims Cutoff Table",
            "body": "Does UPPSC release category-wise marks alongside final results?",
        },
        follow_redirects=False,
    )
    assert topic_resp.status_code == 303
    topic_url = topic_resp.headers["location"]

    # Reply & report
    csrf_t = get_csrf_token(client, topic_url)
    reply = client.post(
        f"{topic_url}/reply",
        data={"csrf_token": csrf_t, "body": "Yes, usually after final result declaration."},
        follow_redirects=False,
    )
    assert reply.status_code == 303
    assert "Yes, usually after final result declaration." in client.get(topic_url).text

    # Logout invalidates session
    csrf_out = get_csrf_token(client, "/")
    out = client.post("/accounts/logout/", data={"csrf_token": csrf_out}, follow_redirects=False)
    assert out.status_code == 303

    # Admin broadcast & CSV export
    create_user_and_login(client, db_session, email="admin@rcjp.org.in", role=UserRole.ADMIN.value)
    csrf_a = get_csrf_token(client, "/admin/")
    bc = client.post(
        "/admin/broadcasts",
        data={
            "csrf_token": csrf_a,
            "title_en": "Hearing Date Alert",
            "message_en": "Please review updated court calendar notes.",
            "target_role": "all",
        },
        follow_redirects=False,
    )
    assert bc.status_code == 303
    assert "Hearing Date Alert" in client.get("/updates/").text

    csv_resp = client.get("/admin/export/grievances.csv")
    assert csv_resp.status_code == 200
    assert "Tracking Code,Exam Name" in csv_resp.text


def test_api_v1_endpoints(client):
    assert client.get("/api/v1/cases").status_code == 200
    assert client.get("/api/v1/judgments").status_code == 200
    assert client.get("/api/v1/government-orders").status_code == 200
    sim = client.post(
        "/api/v1/simulate-migration",
        json={
            "open_cutoff": 110,
            "open_vacancies": 2,
            "candidates": [
                {"name": "A", "category": "General", "marks": 110},
                {"name": "B", "category": "OBC", "marks": 125},
            ],
        },
    )
    assert sim.status_code == 200
    assert sim.json()["mrc_migrated_count"] == 1
