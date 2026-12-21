from db import uid


def workspace(http):
    data = http.get("projects").raise_for_status().json()
    http.headers.update(
        {
            "X-Library-Id": data["library_id"],
            "X-Catalog-Revision": str(data["catalog_revision"]),
        }
    )
    return data["projects"][0]["id"]


def create(http, title):
    pid = workspace(http)
    return (
        http.post(
            "trees",
            json={"project_id": pid, "title": title, "harness_id": "fake"},
            headers={"Idempotency-Key": uid()},
        )
        .raise_for_status()
        .json()
    )


def delete(http, tid):
    path = f"trees/{tid}"
    impact = http.get(path + "/impact?action=delete_tree").raise_for_status().json()
    r = http.delete(
        path,
        headers={
            "Idempotency-Key": uid(),
            "If-Match": str(impact["tree_revision"]),
            "X-Impact-Digest": impact["impact_digest"],
        },
    )
    assert r.status_code == 202, r.text
    return r.json()["operation"]


def undo(http, op):
    return (
        http.post(
            "catalog-operations/" + op["id"] + "/undo",
            headers={"Idempotency-Key": uid()},
        )
        .raise_for_status()
        .json()
    )
