import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app import main as app_main
from app.main import (
    create_access_token,
    hash_password,
    read_access_token,
    verify_password,
)
from app.recommender import FashionRecommender, ModelUnavailable, rank_similarities


class PasswordTests(unittest.TestCase):
    def test_password_hash_verifies_only_the_original_password(self) -> None:
        password_hash = hash_password("a-secure-password")

        self.assertTrue(verify_password("a-secure-password", password_hash))
        self.assertFalse(verify_password("a-different-password", password_hash))


class TokenTests(unittest.TestCase):
    def test_access_token_identifies_user_and_rejects_tampering(self) -> None:
        token = create_access_token(42)
        payload, signature = token.split(".")

        self.assertEqual(read_access_token(token), 42)
        self.assertIsNone(read_access_token(f"{payload}x.{signature}"))


class RecommendationTests(unittest.TestCase):
    def test_ranks_by_cosine_similarity_and_obeys_limit(self) -> None:
        query = np.array([1.0, 0.0], dtype=np.float32)
        catalog = np.array(
            [[0.0, 1.0], [0.8, 0.6], [1.0, 0.0]], dtype=np.float32
        )

        matches = rank_similarities(query, catalog, 2)

        self.assertEqual([index for index, _ in matches], [2, 1])
        np.testing.assert_allclose([score for _, score in matches], [1.0, 0.8])

    def test_upload_returns_recommendations_for_authenticated_user(self) -> None:
        image_buffer = BytesIO()
        Image.new("RGB", (2, 2), color="red").save(image_buffer, format="PNG")

        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "fashion.db"
            with patch.object(app_main, "DATABASE_PATH", database_path):
                app_main.initialize_database()
                with app_main.database() as connection:
                    connection.execute(
                        "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                        ("tester@example.com", "unused"),
                    )

                with patch.object(
                    app_main.recommender,
                    "recommend",
                    return_value=[{"filename": "similar.jpg", "score": 0.9}],
                ) as recommend:
                    client = TestClient(app_main.app)
                    response = client.post(
                        "/api/recommendations?limit=1",
                        headers={
                            "Authorization": f"Bearer {create_access_token(1)}"
                        },
                        files={
                            "image": (
                                "input.png",
                                image_buffer.getvalue(),
                                "image/png",
                            )
                        },
                    )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "matches": [
                    {
                        "filename": "similar.jpg",
                        "score": 0.9,
                        "url": "/catalog/similar.jpg",
                    }
                ]
            },
        )
        recommend.assert_called_once()

    def test_missing_tensorflow_reports_install_command_for_active_environment(self) -> None:
        recommender = FashionRecommender(Path("missing.zip"), Path("unused-data"))

        with patch.dict(sys.modules, {"tensorflow": None}):
            with self.assertRaisesRegex(ModelUnavailable, "requirements.txt"):
                recommender._get_model()


if __name__ == "__main__":
    unittest.main()
