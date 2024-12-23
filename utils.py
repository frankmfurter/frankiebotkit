
def singleton[C](cls: type[C]) -> C:
    return cls()
