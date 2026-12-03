# Mahlkönig Cloud for Home Assistant

Reads the grinds of a Mahlkönig grinder with WiFi (for example the E64 WS) from the Mahlkönig Sync cloud.

- Works with a **home account**: no store ID and no Sync scale needed. It uses the endpoints of the Sync mobile app.
- Fires an event for **every new grind**, so automations can react to a coffee being made.
- Reads the cloud **only when asked** by default, for example by an automation, so it does not poll all day.

Not affiliated with Mahlkönig. The Sync cloud has no public API; the endpoints can change without notice.

## Install

1. In Home Assistant open **Settings → Marketplace**, then **⋮ → Custom repositories**.
2. Add `https://github.com/okaufmann/ha-mahlkoenig-cloud` as an **Integration**.
3. Download **Mahlkönig Cloud** and restart Home Assistant.
4. **Settings → Devices & services → Add integration → Mahlkönig Cloud**. Log in with the email and password of the Sync app.

The password is stored in Home Assistant and only sent to `sync.mahlkoenig.com`.

## What you get

A device **Mahlkönig** with these sensors:

| Sensor | Entity | Value |
|---|---|---|
| Last grind | `sensor.mahlkonig_last_grind` | Time of the last grind. Attributes: target dose, grind size, recipe mode, grinder ID |
| Last dose | `sensor.mahlkonig_last_dose` | Grams |
| Last grind duration | `sensor.mahlkonig_last_grind_duration` | Seconds |
| Grinds today | `sensor.mahlkonig_grinds_today` | Grinds since midnight (from the last read) |

Entity IDs get the area as prefix if you assign the device to one, for example `sensor.kitchen_mahlkonig_last_grind`.

The last grind is kept across restarts and days without coffee.

### Event `mahlkoenig_cloud_grind`

Fired once for every grind that is newer than the last one seen. The first read after installing only records what is there and fires nothing.

```yaml
event_type: mahlkoenig_cloud_grind
data:
  entry_id: 01J...
  event_uuid: 6f0c...
  ground_at: "2026-11-18T07:15:00+00:00"
  device_id: "..."
  dose_g: 18.24
  target_dose_g: 18.0
  grind_size_um: 250
  duration_s: 4.31
  recipe_mode: GBW
  successful: true
```

Grinds the grinder uploads late (after being offline) and that are older than the last grind seen are not announced.

## How often it reads the cloud

**Settings → Devices & services → Mahlkönig Cloud → Configure → Update interval**, in minutes.

- `0` (default): only on request. Ask with the action `homeassistant.update_entity` on any of the sensors.
- Any other value: every that many minutes.

Example: read every 2 minutes, but only while the coffee machine is on.

```yaml
triggers:
  - trigger: time_pattern
    minutes: /2
conditions:
  - condition: state
    entity_id: switch.coffee_machine
    state: "on"
actions:
  - action: homeassistant.update_entity
    target:
      entity_id: sensor.mahlkonig_last_grind
```

React to a coffee:

```yaml
triggers:
  - trigger: event
    event_type: mahlkoenig_cloud_grind
actions:
  - action: notify.notify
    data:
      message: "Coffee: {{ trigger.event.data.dose_g }} g"
```

## Errors

- **Wrong password:** Home Assistant asks for the password again (repair notice). A rejected login is never retried on its own.
- **Cloud not reachable or failing:** one retry after 2 seconds; then the sensors are unavailable until the next successful read. No grind is lost: the next read announces everything newer than the last grind seen.

## Troubleshooting

No grinds showing up? **Settings → Devices & services → Mahlkönig Cloud → ⋮ → Download diagnostics.** It reads the cloud once more for the last 7 days and shows how many events came back, how many were usable, and a few raw events. Email, password and token are removed.

Debug logging shows the count of every read:

```yaml
logger:
  logs:
    custom_components.mahlkoenig_cloud: debug
```

## Development

```sh
uv venv -p 3.14 && uv pip install pytest-homeassistant-custom-component ruff
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```
