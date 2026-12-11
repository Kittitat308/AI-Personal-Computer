from volume import get_volume, set_volume, step_up

level = get_volume()
if level >= 100:
    print("เสียงดังสุดแล้วครับ")
else:
    new_level = step_up(level)
    set_volume(new_level)
    print(f"เพิ่มเสียงเป็น {new_level} เปอร์เซ็นต์แล้วครับ")
