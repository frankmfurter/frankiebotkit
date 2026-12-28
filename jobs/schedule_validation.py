from ..schedule import Day, Hour, Minute, Month, Schedule, Second, Week, Year


_FIXED_RANGES = {
    Year: (1, 9999), Month: (1, 12), Week: (1, 53), Day: (1, 31),
    Hour: (0, 23), Minute: (0, 59), Second: (0, 59),
}


def validate_schedule(value: str) -> Schedule:
    if not isinstance(value, str):
        raise ValueError("Schedule must be a string")
    schedule = Schedule.schedule_from_string(value)
    component = schedule.root
    while component is not None:
        bounds = _FIXED_RANGES.get(type(component))
        if bounds is not None and not bounds[0] <= component.number <= bounds[1]:
            raise ValueError(f"Invalid {type(component).__name__} value: {component.number}")
        component = component.child
    return schedule
