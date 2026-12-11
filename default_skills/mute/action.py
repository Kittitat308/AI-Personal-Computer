from volume import is_muted, mute

if is_muted():
    print("ปิดเสียงอยู่แล้วครับ")
else:
    mute()
    print("ปิดเสียงแล้วครับ")
