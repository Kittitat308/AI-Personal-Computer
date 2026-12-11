from volume import LOWEST, get_volume, set_volume, step_down

level = get_volume()
if level <= LOWEST:
    print("เสียงเบาสุดแล้วครับ")
else:
    new_level = step_down(level)
    set_volume(new_level)
    print(f"ลดเสียงเป็น {new_level} เปอร์เซ็นต์แล้วครับ")
