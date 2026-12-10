"""The extracted HTTP contracts preserve identity and validation behavior."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mplacas.providers import router, schemas


@pytest.mark.parametrize("name", [
    "ProviderAccountView", "PlantNow", "FirstConnectionResult", "PlantDraft",
    "ConnectPreview", "PlantConfirmation", "ConnectConfirmation",
    "ProfileRefreshResult", "HistoryImportResult",
])
def test_legacy_schema_identity(name: str) -> None:
    assert getattr(router, name) is getattr(schemas, name)


def test_plant_confirmation_keeps_validation() -> None:
    assert schemas.PlantConfirmation(name="  Usina  ").name == "Usina"
    with pytest.raises(ValidationError):
        schemas.PlantConfirmation.model_validate({"name": "Usina", "latitude": "12"})
    with pytest.raises(ValidationError):
        schemas.PlantConfirmation.model_validate({"name": "Usina", "unknown": True})
