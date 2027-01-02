"""G9111 reads its parameters as Klipper hands them to a G-code named macro.

G9111 is parsed as classic G-code, so `WIPETEMP=170` arrives as the string
"=170". The macro is rendered from each shipped printer config.
"""
import jinja2
import pytest

from tests.test_cut_retract import macro_gcode

PRINTERS = ["KS1", "KS1M", "K3", "K3M", "KX"]


def render_start(printer_name, **extra_params):
    env = jinja2.Environment("{%", "%}", "{", "}",
                             undefined=jinja2.ChainableUndefined)
    printer = {
        "gcode_macro G9111": {"probing_temp": 140, "wipe_temp": 170,
                              "travel_speed": 200},
        "toolhead": {"extruder": "extruder"},
        "heater_bed": {"temperature": 20},
        "extruder": {"temperature": 20},
        "bed_mesh": {"profiles": {}},
        "save_variables": {"variables": {}},
    }
    params = {"BEDTEMP": "=60", "EXTRUDERTEMP": "=215", "TOOL": "=0"}
    out = env.from_string(
        macro_gcode("printer_%s.cfg" % printer_name, "G9111")
    ).render(printer=printer, params=dict(params, **extra_params),
             action_respond_info=lambda msg: "",
             action_raise_error=lambda msg: pytest.fail(msg))
    return [line.split(";")[0].strip() for line in out.splitlines()]


def nozzle_targets(lines):
    return {float(line.split("S")[1]) for line in lines
            if line.startswith(("M104 S", "M109 S"))}


@pytest.mark.parametrize("printer_name", PRINTERS)
def test_start_macro_uses_the_given_wipe_temperature(printer_name):
    targets = nozzle_targets(render_start(printer_name, WIPETEMP="=173"))
    assert 173.0 in targets, targets
    assert 0.0 not in targets, targets
