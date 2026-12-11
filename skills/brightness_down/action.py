from brightness import Unsupported, get_brightness, set_brightness, step_down

try:
    level = get_brightness()
    if level <= 0:
        print("จอมืดสุดแล้วครับ")
    else:
        new_level = step_down(level)
        set_brightness(new_level)
        print(f"ลดแสงจอเป็น {new_level} เปอร์เซ็นต์แล้วครับ")
except Unsupported:
    print("ปรับแสงจอนี้ไม่ได้ครับ")
