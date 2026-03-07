from app.services.garmin.cleaning import _to_float, _to_int, _round, _dg, _deep_get, safe_divide_and_round

assert _to_float(None) is None
assert _to_float(True) is None
assert _to_float("3.14") == 3.14
assert _to_int("42") == 42
assert _to_int(None) is None
assert _round(3.14159, 2) == 3.14
assert _dg(None, "key") is None
assert _dg({"a": 1}, "a") == 1
assert _deep_get({"a": {"b": 2}}, ["a", "b"]) == 2
assert safe_divide_and_round(10, 3) == 3.33
assert safe_divide_and_round(10, 0) is None
print("All cleaning utility tests passed!")
