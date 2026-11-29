from app.main import app


def test_protected_routes_document_bearer_authentication():
    schema = app.openapi()

    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert schema["paths"]["/books"]["get"]["security"] == [
        {"HTTPBearer": []}
    ]
