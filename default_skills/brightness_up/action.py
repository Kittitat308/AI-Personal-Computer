from brightness import Unsupported, get_brightness, set_brightness, step_up

try:
    level = get_brightness()
    if level >= 100:
        print("จอสว่างสุดแล้วครับ")
    else:
        new_level = step_up(level)
        set_brightness(new_level)
        print(f"เพิ่มแสงจอเป็น {new_level} เปอร์เซ็นต์แล้วครับ")
except Unsupported:
    print("ปรับแสงจอนี้ไม่ได้ครับ")
