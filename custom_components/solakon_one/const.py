"""Constants for the Solakon ONE integration."""

from typing import Any, Final

from homeassistant.const import Platform

DOMAIN: Final = "solakon_one"

CONF_DEVICE_ID: Final = "slave_id"

DEFAULT_MANUFACTURER: Final = "Solakon"
DEFAULT_MODEL: Final = "ONE"
DEFAULT_NAME: Final = "Solakon ONE"
DEFAULT_PORT: Final = 502
DEFAULT_DEVICE_ID: Final = 1
DEFAULT_SCAN_INTERVAL: Final = 30

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# fmt: off
# Register definitions
REGISTERS: dict[str, dict[str, Any]] = {
    # Model Information (Table 3-1)
    "model_name": {"address": 30000, "count": 16, "type": "string", "static": True},
    "serial_number": {"address": 30016, "count": 16, "type": "string", "static": True},
    "mfg_id": {"address": 30032, "count": 16, "type": "string", "static": True},

    # Version Information (Table 3-2)
    # Static registers are read once per connection. A firmware update changes
    # the versions while the connection stays up, so the sensor ones are slow.
    "inverter_version": {"address": 36001, "count": 1, "type": "u16", "interval": "slow"}, # master_version
    "slave_version": {"address": 36002, "count": 1, "type": "u16", "static": True}, # no sensor, diagnostics only
    "pv_version": {"address": 36003, "count": 1, "type": "u16", "interval": "slow"}, # manager_version

    # Battery Version Information (Table 3-3)
    "bms1_version": {"address": 37003, "count": 1, "type": "u16", "interval": "slow"}, # bms1_master_version
    "bms1_design_energy": {"address": 37635, "count": 1, "type": "i16", "scale": 0.1, "unit": "Wh", "interval": "slow"},
    "bms1_force_charge": {"address": 37636, "count": 1, "type": "u16", "interval": "slow"},

    "bms1_max_cell_voltage": {"address": 37619, "count": 1, "type": "u16", "scale": 1, "unit": "mV", "interval": "slow"},
    "bms1_min_cell_voltage": {"address": 37620, "count": 1, "type": "u16", "scale": 1, "unit": "mV", "interval": "slow"},

    "bms1_soh": {"address": 37624, "count": 1, "type": "u16", "scale": 1, "unit": "%", "interval": "slow"},
    "bms1_soc": {"address": 37612, "count": 1, "type": "i16", "scale": 1, "unit": "%", "interval": "slow"},

    # Protocol & Device Info (Table 3-5)
    "protocol_version": {"address": 39000, "count": 2, "type": "u32", "static": True},
    "rated_power": {"address": 39053, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "max_active_power": {"address": 39055, "count": 2, "type": "i32", "scale": 1, "unit": "W"},

    # Status
    "status_1": {"address": 39063, "count": 1, "type": "u16"}, # bitfield16
    "status_3": {"address": 39065, "count": 2, "type": "u32"}, # bitfield32
    "grid_status": {"address": 39065, "count": 2, "type": "bitfield32", "bit": 0}, # true=off-grid, false=grid connected
    "alarm_1": {"address": 39067, "count": 1, "type": "u16"}, #bitfield16
    "alarm_2": {"address": 39068, "count": 1, "type": "u16"}, #bitfield16
    "alarm_3": {"address": 39069, "count": 1, "type": "u16"}, #bitfield16
    "grid_standard_code": {"address": 49079, "count": 1, "type": 'u16', "static": True},

    # PV Input
    "pv1_voltage": {"address": 39070, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "pv1_current": {"address": 39071, "count": 1, "type": "i16", "scale": 100, "unit": "A"},
    "pv1_power": {"address": 39279, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "pv2_voltage": {"address": 39072, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "pv2_current": {"address": 39073, "count": 1, "type": "i16", "scale": 100, "unit": "A"},
    "pv2_power": {"address": 39281, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "pv3_voltage": {"address": 39074, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "pv3_current": {"address": 39075, "count": 1, "type": "i16", "scale": 100, "unit": "A"},
    "pv3_power": {"address": 39283, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "pv4_voltage": {"address": 39076, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "pv4_current": {"address": 39077, "count": 1, "type": "i16", "scale": 100, "unit": "A"},
    "pv4_power": {"address": 39285, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "total_pv_power": {"address": 39118, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "pv_total_energy": {"address": 39601, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},

    # EPS Information
    "eps_voltage": {"address": 39201, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "eps_current": {"address": 39204, "count": 1, "type": "i16", "scale": 10, "unit": "A"},
    "eps_power": {"address": 39216, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "eps_frequency": {"address": 39218, "count": 1, "type": "i16", "scale": 100, "unit": "Hz"},

    # Grid Information
    "grid_r_voltage": {"address": 39123, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "grid_frequency": {"address": 39139, "count": 1, "type": "i16", "scale": 100, "unit": "Hz"},
    "active_power": {"address": 39134, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "reactive_power": {"address": 39136, "count": 2, "type": "i32", "scale": 1000, "unit": "kvar"},
    "power_factor": {"address": 39138, "count": 1, "type": "i16", "scale": 1000},
    "pv_daily_energy": {"address": 39603, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "battery_daily_charge_energy": {"address": 39607, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "battery_daily_discharge_energy": {"address": 39611, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "grid_daily_export_energy": {"address": 39623, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "grid_daily_import_energy": {"address": 39627, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "available_import_power": {"address": 39275, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "available_export_power": {"address": 39277, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "grid_total_export_energy": {"address": 39621, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "grid_total_import_energy": {"address": 39625, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "grid_export_power_limit": {"address": 46616, "count": 2, "type": "i32", "scale": 1, "unit": "W", "rw": True},

    # Meter1/CT1 (Table 2-4)
    "meter1_connect_state": {"address": 38801, "count": 1, "type": "u16", "interval": "slow"},
    "meter1_r_voltage": {"address": 38802, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter1_s_voltage": {"address": 38804, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter1_t_voltage": {"address": 38806, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter1_r_current": {"address": 38808, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter1_s_current": {"address": 38810, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter1_t_current": {"address": 38812, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter1_active_power": {"address": 38814, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter1_r_active_power": {"address": 38816, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter1_s_active_power": {"address": 38818, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter1_t_active_power": {"address": 38820, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter1_reactive_power": {"address": 38822, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter1_r_reactive_power": {"address": 38824, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter1_s_reactive_power": {"address": 38826, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter1_t_reactive_power": {"address": 38828, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter1_apparent_power": {"address": 38830, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter1_r_apparent_power": {"address": 38832, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter1_s_apparent_power": {"address": 38834, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter1_t_apparent_power": {"address": 38836, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter1_power_factor": {"address": 38838, "count": 2, "type": "i32", "scale": 1000},
    "meter1_r_power_factor": {"address": 38840, "count": 2, "type": "i32", "scale": 1000},
    "meter1_s_power_factor": {"address": 38842, "count": 2, "type": "i32", "scale": 1000},
    "meter1_t_power_factor": {"address": 38844, "count": 2, "type": "i32", "scale": 1000},
    "meter1_frequency": {"address": 38846, "count": 2, "type": "i32", "scale": 100, "unit": "Hz"},

    # Meter2/CT2 (Table 2-4)
    "meter2_connect_state": {"address": 38901, "count": 1, "type": "u16", "interval": "slow"},
    "meter2_r_voltage": {"address": 38902, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter2_s_voltage": {"address": 38904, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter2_t_voltage": {"address": 38906, "count": 2, "type": "i32", "scale": 10, "unit": "V"},
    "meter2_r_current": {"address": 38908, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter2_s_current": {"address": 38910, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter2_t_current": {"address": 38912, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "meter2_active_power": {"address": 38914, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter2_r_active_power": {"address": 38916, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter2_s_active_power": {"address": 38918, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter2_t_active_power": {"address": 38920, "count": 2, "type": "i32", "scale": 10, "unit": "W"},
    "meter2_reactive_power": {"address": 38922, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter2_r_reactive_power": {"address": 38924, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter2_s_reactive_power": {"address": 38926, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter2_t_reactive_power": {"address": 38928, "count": 2, "type": "i32", "scale": 10, "unit": "var"},
    "meter2_apparent_power": {"address": 38930, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter2_r_apparent_power": {"address": 38932, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter2_s_apparent_power": {"address": 38934, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter2_t_apparent_power": {"address": 38936, "count": 2, "type": "i32", "scale": 10, "unit": "VA"},
    "meter2_power_factor": {"address": 38938, "count": 2, "type": "i32", "scale": 1000},
    "meter2_r_power_factor": {"address": 38940, "count": 2, "type": "i32", "scale": 1000},
    "meter2_s_power_factor": {"address": 38942, "count": 2, "type": "i32", "scale": 1000},
    "meter2_t_power_factor": {"address": 38944, "count": 2, "type": "i32", "scale": 1000},
    "meter2_frequency": {"address": 38946, "count": 2, "type": "i32", "scale": 100, "unit": "Hz"},

    # Aggregated meter reading (Table 2-5): > 0 = export to grid, < 0 = import from grid
    "meter_collection_active_power": {"address": 39168, "count": 2, "type": "i32", "scale": 1, "unit": "W"},

    # Inverter Information
    "inverter_r_current": {"address": 39126, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "inverter_r_frequency": {"address": 39272, "count": 1, "type": "i16", "scale": 100, "unit": "Hz"},

    # Temperature
    "internal_temp": {"address": 39141, "count": 1, "type": "i16", "scale": 10, "unit": "°C"},
    "bms1_ambient_temp": {"address": 37611, "count": 1, "type": "i16", "scale": 10, "unit": "°C", "interval": "slow"},
    "bms1_max_temp": {"address": 37617, "count": 1, "type": "i16", "scale": 10, "unit": "°C", "interval": "slow"},
    "bms1_min_temp": {"address": 37618, "count": 1, "type": "i16", "scale": 10, "unit": "°C", "interval": "slow"},

    # Energy Statistics
    "cumulative_generation": {"address": 39149, "count": 2, "type": "u32", "scale": 100, "unit": "kWh"},
    "daily_generation": {"address": 39151, "count": 2, "type": "u32", "scale": 100, "unit": "kWh"},

    # Battery Information
    "battery1_voltage": {"address": 39227, "count": 1, "type": "i16", "scale": 10, "unit": "V"},
    "battery1_current": {"address": 39228, "count": 2, "type": "i32", "scale": 1000, "unit": "A"},
    "battery_power": {"address": 39230, "count": 2, "type": "i32", "scale": 1, "unit": "W"},
    "battery_soc": {"address": 39424, "count": 1, "type": "i16", "scale": 1, "unit": "%"},
    "battery_max_charge_current": {"address": 46607, "count": 1, "type": 'i16', "scale": 10, "unit": 'A', "rw": True},
    "battery_max_discharge_current": {"address": 46608, "count": 1, "type": 'i16', "scale": 10, "unit": 'A', "rw": True},
    "battery_total_charge_energy": {"address": 39605, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},
    "battery_total_discharge_energy": {"address": 39609, "count": 2, "type": "u32", "scale": 100, "unit": "kWh", "interval": "slow"},

    # Remote Control Registers (Read/Write)
    "remote_control": {"address": 46001, "count": 1, "type": "u16", "scale": 1, "rw": True},
    "remote_timeout_set": {"address": 46002, "count": 1, "type": "u16", "scale": 1, "unit": "s", "rw": True},
    "remote_active_power": {"address": 46003, "count": 2, "type": "i32", "scale": 1, "unit": "W", "rw": True},
    "remote_timeout_countdown": {"address": 46007, "count": 1, "type": "u16", "scale": 1, "unit": "s"},

    # Control Registers (Read/Write)
    "eps_output": {"address": 46613, "count": 1, "type": "u16", "scale": 1, "rw": True},
    # "import_power_limit": {"address": 46501, "count": 2, "type": "i32", "scale": 1, "unit": "W", "rw": True},
    # "export_peak_limit": {"address": 46504, "count": 2, "type": "i32", "scale": 1, "unit": "W", "rw": True},
    "minimum_soc": {"address": 46609, "count": 1, "type": "u16", "scale": 1, "unit": "%", "rw": True},
    "maximum_soc": {"address": 46610, "count": 1, "type": "u16", "scale": 1, "unit": "%", "rw": True},
    "minimum_soc_ongrid": {"address": 46611, "count": 1, "type": "u16", "scale": 1, "unit": "%", "rw": True},
    "operating_mode": {"address": 49203, "count": 1, "type": "u16", "scale": 1, "rw": True, "interval": "slow"}, # work_mode
    "network_status": {"address": 49240, "count": 1, "type": "u16", "scale": 1, "interval": "slow"},
}
# fmt: on
