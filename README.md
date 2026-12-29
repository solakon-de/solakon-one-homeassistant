# Solakon ONE Home Assistant Integration

A complete Home Assistant custom integration for the Solakon ONE and Solakon ONE Pro using Modbus TCP communication.

> ⚠️ **IMPORTANT**: This is a Home Assistant **Integration**, not an Add-on.
> - Do NOT add this as an Add-on repository
> - Install it through HACS as an Integration (see instructions below)

## Changelog

### Latest Version
**Solakon ONE Pro:**
- 🔋 **Battery capacity**: 2.64 kWh per battery module instead of the 2.11 kWh of the
  Solakon ONE. The device itself reports 2.11 kWh, so the integration corrects the value.
- ⚡ **Charge up to 2400 W**: the battery power slider and the raw `Remote active power`
  accept the rated charge power of the ONE Pro.
- 🏷️ **Model**: the device page shows `ONE Pro`. Entity IDs stay the same.

**Full discharge power for the backup outlet:**
- 🔋 **Discharge up to 1200 W**: the battery power slider, the raw `Remote active power`
  and the grid export power limit accept up to 1200 W again (#321, #324). The remote power
  is the total output of the device, grid plug and backup outlet together, so an 800 W
  cap also cut the backup outlet to 800 W. On BMS firmware 2.006 or newer, a Repairs
  notice explains that the device keeps the grid plug at 800 W by itself. See
  [Discharge power](#discharge-power).

**Cold weather:**
- 🥶 **Battery force charge request** (diagnostic, disabled by default): shows when the
  BMS asks for a charge to protect the battery from deep discharge (register `37636`).
- 📖 **Docs**: why Home Assistant control should be off on frosty nights, with an
  automation that does it, see [Cold Weather](#cold-weather) (#330).

**Backup outlet switch and a tidier device page:**
- 🔌 **Backup outlet**: a switch turns the backup outlet (EPS) on and off, see
  [Backup Outlet](#backup-outlet). It replaces the `Output` select: EPS and UPS work the
  same on the Solakon ONE. The select's registry entry is removed on update; automations
  that use it have to move to the `Backup outlet` switch.
- 🔍 **Diagnostics**: voltages, currents, frequencies, temperatures, power factor, reactive
  power and similar values moved to the Diagnostic section of the device page, so
  Sensors only lists state of charge, power and energy. Entity IDs and history stay the
  same; entities in the Diagnostic section don't appear on the automatically generated
  Overview dashboard.
- 📊 **Ready-made dashboard** to paste, see [Ready-Made Dashboard](#ready-made-dashboard).

**Simpler battery control:**
- 🎛️ **Home Assistant control**: one switch hands the battery to Home Assistant, one
  slider sets its power (positive = discharge up to 800 W, negative = charge up to
  1200 W). The integration keeps the remote control timeout alive on its own, see
  [Battery Control](#battery-control).
- 🧹 **Removed**: `Remote reactive power` (not needed by the Solakon ONE) and the
  `Force mode` / `Force mode duration` / `Force mode power` entities. Their registry
  entries are removed on update; automations that use them have to move to the new
  switch and slider or to the raw remote control entities.
- 🔧 **Raw remote control entities** (`Remote control mode`, `Remote active power`,
  `Remote timeout`, `Remote timeout countdown`) stay for own automations and
  zero-export integrations, but are disabled by default on new installations. The
  mode only offers Off / Force discharge / Force charge: the Solakon ONE ignores the
  controlled target, so the former 9 modes did the same as these three.
- 🐛 **Fixes**: `Remote active power` accepts 1200 W for charging again (#322, #324);
  the `Operating mode` sensor shows the modes the device actually reports.

### Previous Versions
- Initial release with basic monitoring capabilities

## Features

### Monitoring
- Real-time monitoring of all inverter parameters
- PV string monitoring (voltage, current, power)
- Battery management (SOC, power, voltage, current, temperature)
- Energy statistics (total and daily generation)
- Temperature monitoring
- Alarm and status monitoring
- Power factor and grid frequency monitoring
- Grid metering via an external meter or CT (Meter1/CT1 and Meter2/CT2)

### Device Control
- **Battery Control**: hand the battery to Home Assistant and set its charge or
  discharge power with one slider
- **Backup Outlet**: turn the backup outlet (EPS) on and off with one switch
- **Battery SoC Management**: Set minimum and maximum state of charge limits
- **Raw remote control registers** for own automations (disabled by default)

### Integration
- Full UI configuration support
- Configurable update intervals
- Energy Dashboard compatible (solar production works out-of-the-box)
- Battery integration works directly with native energy sensors

## Monitored Sensors

On the device page, **Sensors** only lists what you'd normally look at: state of charge,
power and energy. Voltages, currents, frequencies, temperatures, power factor, reactive
power, cell voltages and similar values are listed under **Diagnostic**.

### Power Sensors
- PV Power (total from all strings)
- Active Power
- Reactive Power
- Load Power
- Battery Power

### Voltage & Current (diagnostic)
- String 1-4 Voltage & Current
- Grid Voltage and Frequency
- Battery Voltage & Current
- EPS (backup outlet) Voltage, Current & Frequency

### Energy Statistics

All counters are seen from the Solakon ONE, not from your house:

- **PV energy**: energy produced by the solar modules connected to the ONE
- **Battery charge energy**: energy that went into the battery (from PV or from the AC side)
- **Battery discharge energy**: energy that came out of the battery
- **Output (AC)**: energy the ONE delivered on its AC side (into the house, and from there possibly into the grid)
- **Charging (AC)**: energy the ONE drew from its AC side, e.g. to charge the battery from the grid
- **Total energy generated** / **Daily energy**: inverter generation counters

These are not your household's grid import and export. For those you need a meter, see
[Grid Import/Export](#grid-importexport-requires-a-meter-or-ct).

The lifetime counters never decrease: a single reading lower than the previous one (e.g.
after a Modbus timeout or a firmware update) is ignored, so it can't cause spikes in the
Energy Dashboard.

Daily counters (PV, battery charge/discharge, output/charging (AC) today) are disabled by
default. The device resets them at its own day boundary, which may not match your Home
Assistant time zone. If you need daily values in your time zone, use a
[Utility Meter](https://www.home-assistant.io/integrations/utility_meter/) on the
lifetime counters instead.

### Battery Information
- Battery Power
- Battery Voltage
- Battery Current
- Battery State of Charge (SOC)
- Battery State of Health (SOH)
- BMS min/max temperature and min/max cell voltage (diagnostic): the current lowest and
  highest value across all cells, not extremes over a time window
- Battery force charge request (diagnostic, disabled by default): on while the BMS asks
  for a charge to keep the battery from deep discharge (register `37636`)

The Solakon ONE has one BMS that covers all connected battery modules, so SoC and SoH
always describe the whole battery.

`Battery capacity` counts 2.11 kWh per module on the Solakon ONE and 2.64 kWh on the
Solakon ONE Pro. The device only reports the number of modules correctly, so an older
2.11 kWh expansion battery on a ONE Pro also counts as 2.64 kWh.

### System Information
- Inverter Temperature (diagnostic)
- Power Factor (diagnostic)
- Grid Frequency (diagnostic)
- Network Status
- Available Import/Export Power: the power the device can currently take in or deliver,
  after derating (e.g. by battery temperature)

### Meter / CT Sensors

These read the Meter1/CT1 (`38801`–`38846`) and Meter2/CT2 (`38901`–`38946`) register
blocks and the aggregated `[Meter collection] Active power` register (`39168`). They
only carry data when an external meter or CT is connected, so **the measurement sensors
are disabled by default** — see [Grid Import/Export](#grid-importexport-requires-a-meter-or-ct)
for how to enable them. The two connection-state entities stay enabled so you can tell
whether a meter is present at all.

- Meter Connection State (Meter 1 / Meter 2) — enabled by default, reports whether the
  inverter sees a meter
- Grid Meter Power (aggregated across meters; positive = export, negative = import)
- Per meter: Power; as diagnostics: Reactive Power, Apparent Power, Power Factor,
  Frequency
- Per meter and phase (R/S/T), as diagnostics: Voltage, Current, Power, Reactive
  Power, Apparent Power, Power Factor

### Control Status Sensors
These sensors display the current values of controllable parameters:
- Backup outlet (switch: on for EPS or UPS, off when disabled)
- Minimum/Maximum/OnGrid SoC Settings
- Operating mode (disabled by default)
- Remote control status and remaining timeout (disabled by default)

## Installation

### Prerequisites
- Home Assistant 2024.1.0 or newer
- HACS (Home Assistant Community Store) installed
- Your Solakon ONE device connected to your network with Modbus TCP enabled

### HACS Installation (Recommended)

1. Open HACS in your Home Assistant instance
2. Click on **"Integrations"** (NOT Add-ons!)
3. Click the **three dots menu** in the top right → **"Custom repositories"**
4. Add this repository URL: `https://github.com/solakon-de/solakon-one-homeassistant`
5. Select category: **"Integration"** (⚠️ NOT "Add-on"!)
6. Click **"Add"**
7. Close the custom repositories dialog
8. Click **"+ Explore & Download Repositories"**
9. Search for **"Solakon ONE"** and install it
10. **Restart Home Assistant**
11. Go to **Settings → Devices & Services**
12. Click **"+ Add Integration"**
13. Search for **"Solakon ONE"** and configure it

### Manual Installation

1. Copy the `custom_components/solakon_one` folder to your Home Assistant's `custom_components` directory
2. Restart Home Assistant
3. Add the integration via Settings → Devices & Services

## Configuration

### Via UI (Recommended)

1. Go to Settings → Devices & Services
2. Click "Add Integration"
3. Search for "Solakon ONE"
4. Enter configuration:
   - **Host**: IP address of your Solakon ONE device
   - **Port**: Modbus TCP port (default: 502)
   - **Device Name**: Friendly name for your device
   - **Modbus Device ID**: Usually 1 (range: 1-247)
   - **Update Interval**: How often to poll (1-300 seconds)

### Changing the IP Address or Port

If your Solakon ONE gets a new IP address, you do not need to delete and re-add
the integration:

1. Go to Settings → Devices & Services
2. Find the **Solakon ONE** entry, click the three dots menu → **"Reconfigure"**
3. Enter the new **Host**, **Port**, or **Modbus Device ID**
4. Submit — Home Assistant verifies the device is reachable and reloads the integration

All entities keep their entity IDs, custom names, and recorded history.

### Network Requirements

- Ensure your Solakon ONE device is connected to your network
- Modbus TCP must be enabled on the device
- Default Modbus TCP port is 502
- Device must be accessible from Home Assistant

## Ready-Made Dashboard

A dashboard with the most important entities, using only cards that come with Home
Assistant:

1. Go to Settings → Dashboards → **Add dashboard** → **New dashboard from scratch**, name
   it e.g. "Solakon ONE" and open it
2. Click the pencil (edit) icon, then the three dots menu → **Raw configuration editor**
3. Replace the content with the YAML below and click **Save**

```yaml
title: Solakon ONE
views:
  - title: Solakon ONE
    path: solakon-one
    type: sections
    max_columns: 3
    sections:
      - type: grid
        cards:
          - type: heading
            heading: Control
            icon: mdi:home-battery
          - type: tile
            entity: switch.solakon_one_home_assistant_control
            name: Home Assistant control
            grid_options:
              columns: full
          - type: entities
            entities:
              - entity: number.solakon_one_battery_power_discharge_charge
                name: Battery power (+ discharge / - charge)
              # Work mode, disabled by default: enable "Operating mode" on the
              # device page first, then remove the # below
              # - entity: sensor.solakon_one_operating_mode
      - type: grid
        cards:
          - type: heading
            heading: Battery
            icon: mdi:battery
          - type: gauge
            entity: sensor.solakon_one_battery_state_of_charge
            name: State of charge
            min: 0
            max: 100
            severity:
              green: 50
              yellow: 20
              red: 0
          - type: tile
            entity: sensor.solakon_one_battery_power
            name: Power
          - type: tile
            entity: sensor.solakon_one_battery_charge_energy
            name: Charge energy
          - type: tile
            entity: sensor.solakon_one_battery_discharge_energy
            name: Discharge energy
      - type: grid
        cards:
          - type: heading
            heading: Solar and inverter
            icon: mdi:solar-power
          - type: tile
            entity: sensor.solakon_one_pv_power
            name: PV power
          - type: tile
            entity: sensor.solakon_one_active_power
            name: AC power
          - type: tile
            entity: sensor.solakon_one_pv_energy
            name: PV energy
          - type: tile
            entity: sensor.solakon_one_output_ac
            name: Output (AC)
          - type: tile
            entity: sensor.solakon_one_charging_ac
            name: Charging (AC)
          - type: history-graph
            hours_to_show: 24
            entities:
              - entity: sensor.solakon_one_pv_power
                name: PV power
              - entity: sensor.solakon_one_active_power
                name: AC power
              - entity: sensor.solakon_one_battery_power
                name: Battery power
      - type: grid
        cards:
          - type: heading
            heading: Grid
            icon: mdi:transmission-tower
          - type: tile
            entity: binary_sensor.solakon_one_grid
            name: Grid
          - type: tile
            entity: sensor.solakon_one_grid_voltage
            name: Voltage
          - type: tile
            entity: number.solakon_one_grid_export_power_limit
            name: Export power limit
          # With a meter or CT: enable "Grid meter power" on the device page
          # first, then remove the # in the next two lines
          # - type: tile
          #   entity: sensor.solakon_one_grid_meter_power
      - type: grid
        cards:
          - type: heading
            heading: Backup outlet
            icon: mdi:power-socket-de
          - type: tile
            entity: switch.solakon_one_backup_outlet
            name: Backup outlet
          - type: tile
            entity: sensor.solakon_one_eps_power
            name: Power
```

The entity IDs above are the ones a new installation gets when Home Assistant runs in
English and the device is named "Solakon ONE". Home Assistant builds them once, when an
entity is created, from the device name and the entity name. They are different if:

- **Your device has another name**: replace `solakon_one_` with your device name in
  lower case, with `_` instead of spaces and without accents, e.g. `solakon_one_office_`
  for "Solakon ONE Office".
- **Home Assistant runs in German**: the IDs are built from the German names, see the
  table below.
- **You installed the integration with an older version**: entity names changed over
  time, and existing entities keep the ID they got when they were created.

To look an ID up, open the entity (e.g. from the device page) → gear icon →
**Entity ID**, or search under Settings → Devices & Services → **Entities**. In the raw
configuration editor, replace each ID that differs. Cards with an ID that doesn't exist
show a warning.

| English (in the YAML above) | German |
|---|---|
| `switch.solakon_one_home_assistant_control` | `switch.solakon_one_steuerung_durch_home_assistant` |
| `number.solakon_one_battery_power_discharge_charge` | `number.solakon_one_speicherleistung_entladen_laden` |
| `sensor.solakon_one_operating_mode` | `sensor.solakon_one_betriebsart` |
| `sensor.solakon_one_battery_state_of_charge` | `sensor.solakon_one_batterie_ladestand` |
| `sensor.solakon_one_battery_power` | `sensor.solakon_one_batterie_leistung` |
| `sensor.solakon_one_battery_charge_energy` | `sensor.solakon_one_batterie_ladeenergie` |
| `sensor.solakon_one_battery_discharge_energy` | `sensor.solakon_one_batterie_entladeenergie` |
| `sensor.solakon_one_pv_power` | `sensor.solakon_one_pv_leistung` |
| `sensor.solakon_one_active_power` | `sensor.solakon_one_leistung` |
| `sensor.solakon_one_pv_energy` | `sensor.solakon_one_pv_energie` |
| `sensor.solakon_one_output_ac` | `sensor.solakon_one_ausgabe_ac` |
| `sensor.solakon_one_charging_ac` | `sensor.solakon_one_ladung_ac` |
| `binary_sensor.solakon_one_grid` | `binary_sensor.solakon_one_netz` |
| `sensor.solakon_one_grid_voltage` | `sensor.solakon_one_netzspannung` |
| `number.solakon_one_grid_export_power_limit` | `number.solakon_one_netz_ausgangsleistungsgrenze` |
| `sensor.solakon_one_grid_meter_power` | `sensor.solakon_one_zahler_netzleistung` |
| `switch.solakon_one_backup_outlet` | `switch.solakon_one_notstrom_steckdose` |
| `sensor.solakon_one_eps_power` | `sensor.solakon_one_steckdose_leistung` |

## Device Control

The integration provides control entities to manage your Solakon ONE device directly from Home Assistant.

### Battery Control

Two entities are all you need to control the battery from Home Assistant:

| Entity | What it does |
|---|---|
| **Home Assistant control** (switch) | Off: the device follows its own work mode and the energy plans of the Solakon app. On: it follows the slider below. |
| **Battery power (+ discharge / - charge)** (number, W) | Positive values discharge, negative values charge, both up to 1200 W (Solakon ONE Pro: charge up to 2400 W). 0 holds the battery. See [Discharge power](#discharge-power). |

While the switch is on, the integration keeps the device in remote control on its own:
it checks the remote control registers on every poll and writes them again where they
differ, for example after a restart of the device. You don't have to set a timeout.

When Home Assistant stops or the integration is reloaded, it switches remote control
off, so the device goes back to its own work mode and energy plans; after a restart the
switch takes over again on the first poll. The switch and the slider keep their values
across restarts of Home Assistant.

> ⚠️ If Home Assistant crashes or loses the connection to the device while the switch is
> on, the device keeps the last power until remote control is switched off (turn the
> switch off once the connection is back) or the device is restarted (switched off and on
> again). Changing the operating mode in the Solakon app does not end remote control
> (tested December 2026). The device has a remote control timeout for this case, and the
> integration keeps it at 10 minutes, but on inverter firmware 2.034 it does not count
> down.

While Home Assistant control is on, the Solakon app's energy plans and modes have no
effect, and the raw remote control entities below should not be used: the integration
would overwrite them on the next poll.

```yaml
automation:
  - alias: "Charge the battery with 1200 W at night"
    trigger:
      - platform: time
        at: "02:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.solakon_one_battery_power_discharge_charge
        data:
          value: -1200
      - service: switch.turn_on
        target:
          entity_id: switch.solakon_one_home_assistant_control
```

### Cold Weather

In winter the battery heater runs from the battery and stops at about 5 % state of
charge. While Home Assistant control (or the raw remote control) is on, the device does
not recharge this reserve from the grid. If the cells cool below 0 °C overnight and
remote control is switched off later, the device first charges the cold battery back to
5 % from the grid and only then heats it again (#330). Charging lithium cells below 0 °C
wears them.

Switch Home Assistant control off before the cells get that cold, so the device keeps
its reserve and heats on its own:

```yaml
automation:
  - alias: "Hand the battery back to the device when it gets cold"
    trigger:
      - platform: numeric_state
        entity_id: sensor.solakon_one_battery_min_temperature
        below: 2
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.solakon_one_home_assistant_control
```

`Battery min temperature` is the coldest cell. `Battery force charge request` (disabled
by default) shows when the BMS asks for a charge to protect the battery.

### Backup Outlet

The **Backup outlet** switch turns the backup outlet (EPS) of the Solakon ONE on and off
(register `46613`). On: the outlet keeps supplying power from the battery and PV when
the grid fails, with a switchover in under 10 ms; in off-grid operation the battery is
discharged down to `Minimum state of charge`. Off: the outlet is disabled.

The device knows two modes for the outlet, EPS (emergency power supply) and UPS
(uninterruptible power supply). On the Solakon ONE both work the same, so the switch
turns the outlet on in EPS mode and also shows UPS (e.g. set in the Solakon app) as on.

The switch replaces the former `Output` select (Disable / EPS / UPS). Its registry entry
is removed on update; automations that used `select.select_option` on it have to use
`switch.turn_on` / `switch.turn_off` on the `Backup outlet` switch instead.

### Number Entities

**Battery SoC Management**
- `Minimum SoC Control`: Set minimum battery state of charge (0-100%)
- `Maximum SoC Control`: Set maximum battery state of charge (0-100%)
- `Minimum SoC OnGrid Control`: Set minimum SoC when grid-connected (0-100%)

**Power Limit**
- `Grid export power limit`: Maximum power that is exported to the grid (0-1200W)

### Raw Remote Control (advanced)

For own automations and zero-export integrations that control the registers
themselves. These entities are disabled by default on new installations; enable them
under Settings → Devices & Services → Solakon ONE → entities. Don't use them while
Home Assistant control is on.

| Entity | Register | Values |
|---|---|---|
| `Remote control mode` | `46001` | `Off`, `Force discharge` (positive power discharges), `Force charge` (positive power charges) |
| `Remote active power` | `46003` | W, signed; the sign that discharges depends on the mode |
| `Remote timeout` | `46002` | seconds, 0-65535 |
| `Remote timeout countdown` | `46007` | seconds left (sensor) |

How the Solakon ONE handles them (December 2026):
- The mode's direction bit only sets the sign of the power: with `Force discharge`
  positive values discharge and negative values charge, with `Force charge` the other
  way round. The controlled target (AC, battery, grid) is ignored by the Solakon ONE.
- A timeout of **0 switches remote control off immediately**. The countdown only
  restarts when the timeout is written again. When it reaches 0, the device clears the
  mode and the power and falls back to its work mode and energy plans. On inverter
  firmware 2.034 the countdown does not run (tested December 2026): the remaining time
  stays at the value written, and remote control stays on until it is switched off or
  the device is restarted. Changing the work mode does not end it.
- Recommended order: timeout, mode, power. Refresh the timeout before it runs out;
  the power only needs to be written when it changes.
- Field reports: the firmware sometimes ignores a write to the mode when the timeout
  doesn't change with it. Write a different timeout before every mode write (e.g.
  alternate between T and T - 1), wait about a second, then write the mode, and read
  the mode back. Home Assistant control does this on its own.
- While remote control is active it overrides the work mode and the energy plans.
  Discharging stops at `Minimum SoC OnGrid`; charging can go up to 100 %.
- None of these registers survives a restart of the device.

Energy plans and modes set in the Solakon app (e.g. *Smart meter mode*, *Überschussladen*)
are not visible over Modbus. Settings changed here are applied on the device but are not
shown in the Solakon app or web portal.

### Discharge power

The battery power slider and `Remote active power` set the **total** output of the
device: what goes out through the grid plug plus what the backup outlet draws. They
accept up to 1200 W in both directions. The Solakon ONE Pro charges with up to 2400 W.

- With battery control unit (BMS) firmware 2.006 or newer, the device keeps the grid
  plug at 800 W by itself, also under remote control. A setpoint of 1200 W with
  1000 W on the backup outlet supplies the outlet from the battery and sends only
  the remaining 200 W to the grid plug; with nothing on the outlet the device stays
  at 800 W. As soon as the device is told to discharge more than 800 W (by the
  slider, the raw entities or anything else), a notice under **Settings > Repairs**
  says so; ignore it there to hide it for good.
- Older firmware does not limit the grid plug: a setpoint above 800 W is fed into the
  grid as it is. Where feed-in is limited to 800 W (e.g. balcony systems in Germany),
  keep the setpoint at 800 W or update the firmware in the Solakon app.

> ⚠️ **Warning**: Modifying these settings can affect your system's operation. Make sure you understand what each setting does before changing it. Some settings may require the device to be in specific modes to take effect.

## Troubleshooting

### Connection Issues

1. Verify network connectivity:
   ```bash
   ping <device-ip>
   ```

2. Test Modbus connection:
   ```bash
   telnet <device-ip> 502
   ```

3. Check Home Assistant logs:
   ```
   Settings → System → Logs → Search for "solakon"
   ```

### Common Issues

- **Cannot connect**: Verify IP address and port are correct — if the device's IP changed, use *Reconfigure* (see [Changing the IP Address or Port](#changing-the-ip-address-or-port))
- **No data**: Check Modbus device ID (usually 1)
- **Intermittent data**: Increase update interval if network is slow
- **Missing sensors**: Some sensors only appear if hardware is present (e.g., battery sensors)
- **Setting a value fails**: If the device does not accept a write or is not connected, the action (e.g. `number.set_value`, `switch.turn_on`) fails with an error instead of silently keeping the old value. The log shows the register address and the Modbus response.

## Energy Dashboard Integration

### Solar Production (Works Out-of-the-Box)

To add solar production to your Energy Dashboard:

1. Go to Settings → Dashboards → Energy
2. Under **Solar production**, select "PV Energy" and "PV Power"

### Battery Integration (Works Directly)

The integration provides native `Battery charge energy` and `Battery discharge energy` sensors, so no helpers are needed for the Energy Dashboard:

1. Go to Settings → Dashboards → Energy
2. Under **Battery systems**, click "Add battery system".
3. Configure:
   - **Energy going in to the battery**: Select the `Battery charge energy` sensor.
   - **Energy going out of the battery**: Select the `Battery discharge energy` sensor.

#### Optional: Real Time Power Display

If you also want live power values on the battery card, create two template power sensors first.

Go to Settings → Devices & Services → Helpers → Create Helper → Template → Template a sensor

Create two template sensors with the following settings:

**Battery Discharge Power:**
- Name: `Battery Discharge Power`
- State template: `{{ max(0, states('sensor.solakon_one_battery_power') | float(default=0)) }}`
- Unit of measurement: `W`
- Device class: `Power`
- State class: `Measurement`

**Battery Charge Power:**
- Name: `Battery Charge Power`
- State template: `{{ max(0, 0 - states('sensor.solakon_one_battery_power') | float(default=0)) }}`
- Unit of measurement: `W`
- Device class: `Power`
- State class: `Measurement`

#### Assign the Power Sensors

Back on the battery system card, you can assign the template sensors created above for real time information:
   - **Power going in to the battery**: Select the `Battery Charge Power` template sensor.
   - **Power going out of the battery**: Select the `Battery Discharge Power` template sensor.

### Grid Import/Export (Requires a Meter or CT)

The Modbus protocol does expose grid-side metering, but only through an external meter
or CT: the Meter1/CT1 block (`38801`–`38846`), the Meter2/CT2 block (`38901`–`38946`),
and the aggregated `[Meter collection] Active power` register (`39168`). The
integration reads all of them, but the meter sensors are **disabled by default**
because the registers stay at zero on systems without a meter.

#### Enable the Meter Sensors

1. Check the `Meter 1` (or `Meter 2`) diagnostic entity on the device page. It reports
   the meter's connection state — if it stays `Disconnected`, the inverter does not see
   a meter and the remaining sensors will not produce useful values.
2. On the device page, open **+N entities not shown** and enable the meter sensors you
   want. `Grid meter power` is the aggregated reading:
   **positive = exporting to the grid, negative = importing from the grid**.

#### Add Grid Import/Export to the Energy Dashboard

The Energy Dashboard needs energy (kWh), while the meter registers report power (W), so
the signed power sensor has to be split and integrated. This mirrors the battery
workaround above.

Go to Settings → Devices & Services → Helpers → Create Helper → Template → Template a sensor
and create:

**Grid Import Power:**
- Name: `Grid Import Power`
- State template: `{{ max(0, 0 - states('sensor.solakon_one_grid_meter_power') | float(default=0)) }}`
- Unit of measurement: `W`
- Device class: `Power`
- State class: `Measurement`

**Grid Export Power:**
- Name: `Grid Export Power`
- State template: `{{ max(0, states('sensor.solakon_one_grid_meter_power') | float(default=0)) }}`
- Unit of measurement: `W`
- Device class: `Power`
- State class: `Measurement`

Then create an **Integral sensor** helper for each of the two (Create Helper → Integral
sensor), with metric prefix `k` and time unit `h` to get kWh. Finally, in
Settings → Dashboards → Energy, use the resulting kWh sensors under **Grid consumption**
(import) and **Return to grid** (export).

> **Note**: These sensors have not been verified against hardware with a meter attached.
> If the sign convention or scaling looks wrong on your system, please
> [open an issue](https://github.com/solakon-de/solakon-one-homeassistant/issues).

### Solakon PowerTracker IR Integration

You can integrate the Solakon PowerTracker IR via Home Assistant's REST sensor. Add the following to your `configuration.yaml`:

```yaml
rest:
  - resource: "http://<TRACKER_IP>/api/v1/status"
    scan_interval: 1
    sensor:
      - name: "Solakon PowerTracker IR"
        value_template: "{{ value_json.extracted.instantaneous_power_w }}"
```

Replace `<TRACKER_IP>` with the IP address of your PowerTracker IR.

> **Note**: After adding this configuration, reload the REST integration via Developer Tools → YAML → REST. A full Home Assistant restart is not required.

## Automation Examples

### Battery Power Monitoring
```yaml
automation:
  - alias: "Battery Discharging Alert"
    trigger:
      - platform: numeric_state
        entity_id: sensor.solakon_one_battery_power
        above: 5000  # Alert when discharging more than 5kW
    action:
      - service: notify.mobile_app
        data:
          message: "Battery is discharging at high rate!"
```

### Control Battery SoC Based on Time
```yaml
automation:
  - alias: "Set Battery Limits for Night"
    trigger:
      - platform: time
        at: "22:00:00"
    action:
      - service: number.set_value
        target:
          entity_id: number.solakon_one_minimum_state_of_charge
        data:
          value: 20
      - service: number.set_value
        target:
          entity_id: number.solakon_one_maximum_state_of_charge
        data:
          value: 100
```

### Turn the Backup Outlet On When the Grid Fails
```yaml
automation:
  - alias: "Enable the backup outlet on grid loss"
    trigger:
      - platform: state
        entity_id: binary_sensor.solakon_one_grid
        to: "off"
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.solakon_one_backup_outlet
```

## Device Control via Entities

Device control is implemented using Home Assistant entities (Switch, Number and Select entities). Use these entities in your dashboards and automations:

**Available Control Entities:**
- `switch.solakon_one_home_assistant_control`: Hand the battery to Home Assistant
- `number.solakon_one_battery_power_discharge_charge`: Battery power while Home Assistant controls it
- `switch.solakon_one_backup_outlet`: Backup outlet on/off
- `number.solakon_one_minimum_state_of_charge`: Minimum battery SoC
- `number.solakon_one_maximum_state_of_charge`: Maximum battery SoC
- `number.solakon_one_minimum_state_of_charge_on_grid`: Minimum SoC when grid-connected
- `number.solakon_one_grid_export_power_limit`: Grid export power limit
- Raw remote control (disabled by default): `select.solakon_one_remote_control_mode`,
  `number.solakon_one_remote_control_power`, `number.solakon_one_remote_control_timeout`

The exact entity IDs depend on the device name and the language Home Assistant used
when the entities were created, see [Ready-Made Dashboard](#ready-made-dashboard);
check them under Settings → Entities.

**Future Services (Planned):**
- `solakon_one.refresh_data`: Manually refresh all sensor data
- `solakon_one.set_time_of_use`: Configure TOU schedules

## Support

For issues or questions:
- Report issues on [GitHub](https://github.com/solakon-de/solakon-one-homeassistant/issues)

## License

This integration is provided as-is under the MIT License.
