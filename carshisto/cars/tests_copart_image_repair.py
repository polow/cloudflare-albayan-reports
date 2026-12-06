from types import SimpleNamespace
from unittest import TestCase

from cars.copart.mapper import CopartMapper


class CopartImageMappingTests(TestCase):
    def test_fills_missing_image_fields_without_overwriting_existing_urls(self):
        car = SimpleNamespace(
            imageL1="https://example.invalid/existing-low.jpg",
            imageH1="https://example.invalid/existing-high.jpg",
            imageL2=None,
            imageH2="",
        )
        payload = {
            "data": {
                "imagesList": {
                    "IMAGE": [
                        {
                            "imageSeqNumber": 1,
                            "fullUrl": "https://example.invalid/new-low-1.jpg",
                            "highResUrl": "https://example.invalid/new-high-1.jpg",
                        },
                        {
                            "imageSeqNumber": 2,
                            "fullUrl": "https://example.invalid/low-2.jpg",
                            "highResUrl": "https://example.invalid/high-2.jpg",
                        },
                    ]
                }
            }
        }

        CopartMapper.update_images(car, payload)

        self.assertEqual(
            car.imageL1, "https://example.invalid/existing-low.jpg"
        )
        self.assertEqual(
            car.imageH1, "https://example.invalid/existing-high.jpg"
        )
        self.assertEqual(car.imageL2, "https://example.invalid/low-2.jpg")
        self.assertEqual(car.imageH2, "https://example.invalid/high-2.jpg")
