"""ฟังก์ชันแก้ข้อความจาก STT

ใช้งาน:
    from speech.stt.text_fix import fix_text
    fix_text("ปิดคอมพิวเตอร์ในอีก๓๐นาที")  # -> "ปิดคอมพิวเตอร์ในอีก 30 นาที"
"""

import re
from pathlib import Path

WORDS_PATH = Path(__file__).resolve().parent / "words.txt"

_THAI_TO_ARABIC = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

# ตัวอักษร = อังกฤษ + พยัญชนะ/สระ/วรรณยุกต์ไทย (ไม่รวมเลขไทย)
_LETTER = "A-Za-zก-ฺเ-๎"
_LETTER_THEN_DIGIT = re.compile(f"([{_LETTER}])(?=[0-9])")
_DIGIT_THEN_LETTER = re.compile(f"([0-9])(?=[{_LETTER}])")

# คำลงท้ายกลางประโยค: ต้องมีอะไรอยู่ข้างหน้า (ไม่ใช่หัว) และมีตัวอักษร/เลขต่อท้าย (ไม่ใช่ท้าย)
_PARTICLE = re.compile(f"(?<=.)(ครับ|ค่ะ)(?=[{_LETTER}0-9])")

# "ก็" หน้าประโยคที่ STT ได้ยินจากเสียงเริ่มพูด เช่น "ก็เปิดยูทูป"
# ยกเว้น "ก็ได้" ซึ่งเป็นคำตอบที่มีความหมาย
_LEADING_KO = re.compile(r"^ก็\s*(?!ได้)(?=\S)")


def thai_digits_to_arabic(text: str) -> str:
    """แปลงเลขไทย ๐-๙ เป็นเลขอารบิก 0-9 ตัวอักษรอื่นไม่เปลี่ยน"""
    return text.translate(_THAI_TO_ARABIC)


def space_around_digits(text: str) -> str:
    """ถ้าหน้าหรือหลังตัวเลขติดกับตัวอักษร ให้เคาะ 1 ที (มีช่องว่างอยู่แล้วไม่เพิ่ม)"""
    text = _LETTER_THEN_DIGIT.sub(r"\1 ", text)
    return _DIGIT_THEN_LETTER.sub(r"\1 ", text)


def space_after_particles(text: str) -> str:
    """ครับ/ค่ะ ที่อยู่กลางประโยค (ไม่ใช่หัว/ท้าย) ให้เคาะ 1 ที ด้านขวา"""
    return _PARTICLE.sub(r"\1 ", text)


def remove_leading_ko(text: str) -> str:
    """ลบ "ก็" หน้าประโยค (ไม่ลบ "ก็ได้" และไม่ลบถ้าทั้งประโยคมีแค่ "ก็")"""
    return _LEADING_KO.sub("", text)


# words.txt อ่านใหม่เมื่อไฟล์ถูกแก้ (เทียบเวลาแก้ไฟล์)
_words_cache: dict = {"mtime": None, "exact": None, "table": {}, "fuzzy": []}


def _load_words() -> dict:
    try:
        mtime = WORDS_PATH.stat().st_mtime
    except OSError:
        return {"exact": None, "table": {}, "fuzzy": []}
    if mtime == _words_cache["mtime"]:
        return _words_cache
    table: dict[str, str] = {}
    for line in WORDS_PATH.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        target, heard = (part.strip() for part in line.split("=", 1))
        for word in heard.split(","):
            if word.strip() and target:
                table[word.strip()] = target
    # คำยาวก่อน เพื่อให้ "กูเกิ้ลคาเลนด้า" ชนะ "กูเกิ้ล"
    ordered = sorted(table, key=len, reverse=True)
    exact = re.compile("|".join(map(re.escape, ordered))) if ordered else None
    fuzzy = [(word, 1 if len(word) < 10 else 2) for word in ordered if len(word) >= 6]
    _words_cache.update(mtime=mtime, exact=exact, table=table, fuzzy=fuzzy)
    return _words_cache


def _distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (ca != cb))
    return row[-1]


def _mark(target: str) -> str:
    # ใส่ \0 ครอบคำที่แทนแล้ว กันไม่ให้ถูกแทนซ้ำ; ภาษาอังกฤษเว้นวรรคหน้าหลัง
    return f"\0 {target} \0" if target.isascii() else f"\0{target}\0"


def replace_words(text: str) -> str:
    """แทนคำจาก words.txt: ตรงตัวก่อน แล้วค่อยหาคำที่สะกดใกล้เคียง"""
    words = _load_words()
    if words["exact"] is None:
        return text
    text = words["exact"].sub(lambda m: _mark(words["table"][m.group()]), text)
    for word, limit in words["fuzzy"]:
        pieces = text.split("\0")
        # ชิ้นเลขคี่คือคำที่แทนแล้ว
        for index in range(0, len(pieces), 2):
            piece = pieces[index]
            best = None
            for size in range(len(word) - limit, len(word) + limit + 1):
                for start in range(0, len(piece) - size + 1):
                    window = piece[start:start + size]
                    if " " in window:
                        continue
                    d = _distance(window, word)
                    if d <= limit and (best is None or d < best[0]):
                        best = (d, start, size)
            if best:
                _, start, size = best
                pieces[index] = piece[:start] + _mark(words["table"][word]) + piece[start + size:]
        text = "\0".join(pieces)
    return " ".join(text.replace("\0", "").split())


def fix_text(text: str) -> str:
    """รวมทุกกฎ ตามลำดับ: ลบ "ก็" หน้าประโยค -> แทนคำจาก words.txt -> เลขไทย
    -> เลขอารบิก -> เว้นวรรครอบตัวเลข -> เว้นวรรคหลังครับ/ค่ะ"""
    text = replace_words(remove_leading_ko(text.strip()))
    text = space_around_digits(thai_digits_to_arabic(text))
    return space_after_particles(text)


if __name__ == "__main__":
    tests = [
        ("ปิดคอมพิวเตอร์ในอีก๓๐นาที", "ปิดคอมพิวเตอร์ในอีก 30 นาที"),
        ("ปรับเสียงลำโพงเป็น ๕๐ เปอร์เซ็นต์", "ปรับเสียงลำโพงเป็น 50 เปอร์เซ็นต์"),
        ("ประชุม๙โมง๑๕นาที", "ประชุม 9 โมง 15 นาที"),
        ("ไปที่5ชั้น", "ไปที่ 5 ชั้น"),
        ("ดู PDF2ไฟล์", "ดู PDF 2 ไฟล์"),
        ("ปรับเป็น50%", "ปรับเป็น 50%"),
        ("ราคา3.5บาท", "ราคา 3.5 บาท"),
        ("ไม่มีตัวเลข", "ไม่มีตัวเลข"),
        ("123 อยู่แล้ว", "123 อยู่แล้ว"),
        ("", ""),
        ("ได้ครับเปิดยูทูปให้หน่อย", "ได้ครับ เปิด YouTube ให้หน่อย"),
        ("ได้ค่ะเดี๋ยวเปิดให้นะคะ", "ได้ค่ะ เดี๋ยวเปิดให้นะคะ"),
        ("ได้ไหมคะเดี๋ยวเปิดให้", "ได้ไหมคะเดี๋ยวเปิดให้"),
        ("รับทราบครับ", "รับทราบครับ"),
        ("ครับผมเปิดให้", "ครับผมเปิดให้"),
        ("ได้ครับ.", "ได้ครับ."),
        ("ได้ครับ เปิดให้", "ได้ครับ เปิดให้"),
        ("ดูคะแนนสอบ", "ดูคะแนนสอบ"),
        ("โอเคค่ะ๕นาที", "โอเคค่ะ 5 นาที"),
        ("ก็เปิดยูทูป", "เปิด YouTube"),
        ("ก็ เปิดเพลงลูกทุ่ง", "เปิดเพลงลูกทุ่ง"),
        ("ก็เปิดข่าวช่อง๓", "เปิดข่าวช่อง 3"),
        ("ก็ได้", "ก็ได้"),
        ("ก็ได้ครับเปิดเลย", "ก็ได้ครับ เปิดเลย"),
        ("ก็", "ก็"),
        ("เปิดก็ได้", "เปิดก็ได้"),
        # words.txt: ตรงตัว, คำยาวชนะคำสั้น, สะกดใกล้เคียง
        ("เปิดเฟซบุ๊คให้หน่อย", "เปิด Facebook ให้หน่อย"),
        ("เช็คกูเกิ้ลคาเลนด้าให้หน่อย", "เช็ค Google Calendar ให้หน่อย"),
        ("ปิดกูเกิล", "ปิด Google"),
        ("มีข้อความในเมเซ็นเจอร์ไหม", "มีข้อความใน Messenger ไหม"),
        ("ฉันอยากดูหนังในเน็ตฟิก", "ฉันอยากดูหนังใน Netflix"),
        ("เข้าจีเมล", "เข้า Gmail"),
        ("เปิด YouTube ให้หน่อย", "เปิด YouTube ให้หน่อย"),
        ("เปิดยูทูปช่อง๓", "เปิด YouTube ช่อง 3"),
        # ต้องไม่แทน
        ("เช็คอีเมลเช้านี้ให้หน่อย", "เช็คอีเมลเช้านี้ให้หน่อย"),
        ("ซื้อของออนไลน์", "ซื้อของออนไลน์"),
        ("วันนี้ฉันมีนัดอะไรบ้าง", "วันนี้ฉันมีนัดอะไรบ้าง"),
        ("เปิดเพลงลูกทุ่งให้หน่อย", "เปิดเพลงลูกทุ่งให้หน่อย"),
        ("สรุปเมลเช้านี้ให้หน่อย", "สรุปเมลเช้านี้ให้หน่อย"),
        ("สั่งของในช้อปปี้", "สั่งของใน Shopee"),
        ("ไปช้อปปิ้งที่ห้าง", "ไปช้อปปิ้งที่ห้าง"),
        ("ทวิตส่วนตัว", "ทวิตส่วนตัว"),
        ("สารนี้ไวไฟมาก", "สารนี้ไวไฟมาก"),
        ("เปิดกูเกิลแมพไปเชียงใหม่", "เปิด Google Maps ไปเชียงใหม่"),
    ]
    for given, expected in tests:
        got = fix_text(given)
        assert got == expected, f"{given!r}: ได้ {got!r} ต้องได้ {expected!r}"
    assert thai_digits_to_arabic("๕๐") == "50"
    print(f"ผ่านทั้งหมด {len(tests)} กรณี")
