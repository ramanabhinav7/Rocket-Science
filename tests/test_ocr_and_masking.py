from pathlib import Path

from app.masking import mask_transcript
from app.ocr import read_screen

FIXTURES = Path(__file__).parent / "fixtures"


def test_reads_atm_error_screen():
    jpeg = (FIXTURES / "atm_unable_to_read.jpg").read_bytes()
    screen = read_screen([jpeg, jpeg])
    assert screen.text_ok
    assert "UNABLE TO READ CARD" in screen.text
    assert screen.lines.count("UNABLE TO READ CARD") == 1  # de-duplicated across frames


def test_blank_frame_is_not_text_ok():
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (640, 360), (0, 0, 0)).save(buf, "JPEG")
    assert not read_screen([buf.getvalue()]).text_ok


def test_card_numbers_always_masked():
    assert mask_transcript("my card is 4321 5678 9012 3456", False) == "my card is ####"
    assert mask_transcript("card 4321-5678-9012-3456 lost", False) == "card #### lost"


def test_amounts_kept_unless_secret_spoken():
    assert mask_transcript("5000 rupaye kat gaye", False) == "5000 rupaye kat gaye"
    assert mask_transcript("mera pin 2580 hai", True) == "mera pin #### hai"
