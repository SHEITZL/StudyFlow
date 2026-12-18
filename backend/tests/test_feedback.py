from base64 import b64decode

from app.api import feedback

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aPdYAAAAASUVORK5CYII="


def image(content=PNG, media_type="image/png"):
    return {"type": "image", "media_type": media_type, "content": content}


def create(client, headers=None, blocks=None):
    return client.post("/api/feedback", headers=headers or {}, json={
        "category": "bug", "area": "Studien", "reference": "S-101",
        "blocks": blocks if blocks is not None else [
            {"type": "text", "text": "Studie öffnen.\n"}, image(), {"type": "text", "text": "\nFehlermeldung erscheint."},
        ],
    })


def test_feedback_preserves_inline_order_and_protects_images_and_admin_actions(client, user_headers):
    response = create(client, user_headers)
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["number"] == "FB-0001" and entry["status"] == "new"
    path = f"/api/feedback/{entry['id']}"
    assert client.get(path, headers=user_headers).json()["blocks"] == [
        {"type": "text", "text": "Studie öffnen.\n"},
        {"type": "image", "position": 1},
        {"type": "text", "text": "\nFehlermeldung erscheint."},
    ]
    for headers in ({}, user_headers):
        picture = client.get(f"{path}/images/1", headers=headers)
        assert picture.status_code == 200 and picture.content == b64decode(PNG)
        assert picture.headers["content-type"] == "image/png"
        assert picture.headers["x-content-type-options"] == "nosniff"

    other = {"X-Dev-User": "OTHER"}
    assert client.post("/api/users", json={"username": "OTHER", "role": "user"}).status_code == 201
    assert client.get("/api/feedback", headers=other).json() == []
    assert client.get(path, headers=other).status_code == 404
    assert client.get(f"{path}/images/1", headers=other).status_code == 404
    assert client.get("/api/feedback?scope=all", headers=user_headers).status_code == 403
    assert client.patch(f"{path}/status", json={"status": "review"}, headers=user_headers).status_code == 403
    assert client.post(f"{path}/comments", json={"text": "Antwort"}, headers=user_headers).status_code == 403

    assert client.patch(f"{path}/status", json={"status": "review"}).status_code == 200
    assert client.post(f"{path}/comments", json={"text": "Ich prüfe das."}).status_code == 201
    assert client.get("/api/feedback").json() == []
    assert len(client.get("/api/feedback?scope=all&category=bug&status=review").json()) == 1
    assert client.get("/api/feedback?scope=all&status=done").json() == []
    mine = client.get("/api/feedback", headers=user_headers).json()
    assert mine[0]["status"] == "review"
    assert client.get(path, headers=user_headers).json()["comments"][0]["text"] == "Ich prüfe das."


def test_feedback_validation_does_not_save_partial_data(client, user_headers, monkeypatch):
    text = {"type": "text", "text": "Beispiel"}
    for blocks, code in [
        ([image()], "description_invalid"),
        ([text, image(), image(media_type="image/jpeg")], "image_invalid"),
        ([text, image(content="%%%%")], "image_invalid"),
        ([text, image(), image(), image(), image()], "too_many_images"),
    ]:
        rejected = create(client, user_headers, blocks)
        assert rejected.status_code == 422 and rejected.json()["detail"]["code"] == code
    monkeypatch.setattr(feedback, "MAX_IMAGE_BYTES", 8)
    too_large = create(client, user_headers)
    assert too_large.status_code == 413 and too_large.json()["detail"]["code"] == "image_too_large"
    assert client.get("/api/feedback?scope=all").json() == []
