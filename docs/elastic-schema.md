# Elasticsearch Schema

Reference for indices and field mappings used by Socrates. Documents follow the
[Elastic Common Schema (ECS)](https://www.elastic.co/guide/en/ecs/current/index.html)
field-naming conventions.

## Indices

| Index     | Purpose                                                         | Source                |
| --------- | --------------------------------------------------------------- | --------------------- |
| `botsv3`  | Synthetic security events (auth, config, transactions, comms).  | `scripts/generate.py` |

The index is created on first load with dynamic mappings (no explicit mapping
template is currently applied). Field types listed below are inferred from the
values written by the generator.

## `botsv3`

### Event categories and actions

`event.category` groups events by domain; `event.action` is the specific verb.

| `event.category`  | `event.action`             | Notes                                           |
| ----------------- | -------------------------- | ----------------------------------------------- |
| `authentication`  | `login_success`            | Includes new-country and service-account variants. |
| `authentication`  | `login_failed`             | Some come from non-home IPs.                    |
| `authentication`  | `mfa_push`                 | `event.outcome` is `success` or `failure`.      |
| `configuration`   | `rdp_enabled`              | Emitted by admin users.                         |
| `transaction`     | `wire_transfer_approved`   | Carries `transaction.amount` / `transaction.currency`. |
| `communication`   | `phone_call_inbound`       | Carries `source.phone.*`.                       |

### Field mappings

| Field                            | Type     | Description                                                         |
| -------------------------------- | -------- | ------------------------------------------------------------------- |
| `@timestamp`                     | date     | UTC event time, ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`).                  |
| `event.kind`                     | keyword  | Always `event`.                                                     |
| `event.category`                 | keyword  | See category table above.                                           |
| `event.action`                   | keyword  | See action table above.                                             |
| `event.outcome`                  | keyword  | `success` or `failure`.                                             |
| `user.name`                      | keyword  | Account that performed the action.                                  |
| `user.type`                      | keyword  | Set to `service` for service-account events.                        |
| `user.risk.calculated_level`     | keyword  | `medium` or `high` when risk has been computed.                     |
| `host.name`                      | keyword  | Workstation or server hostname (e.g. `WS-014`, `WIN-FIN-07`).       |
| `source.ip`                      | ip       | Source IPv4 of the event.                                           |
| `source.geo.country_name`        | keyword  | Full country name (e.g. `United States`).                           |
| `source.geo.country_iso_code`    | keyword  | ISO-3166-1 alpha-2 code (e.g. `US`).                                |
| `source.phone.number`            | keyword  | Caller number for `phone_call_inbound` events.                      |
| `source.phone.country_name`      | keyword  | Country name associated with the caller number.                     |
| `transaction.amount`             | float    | Wire transfer amount.                                               |
| `transaction.currency`           | keyword  | ISO-4217 currency code (currently always `USD`).                    |
| `labels.scenario`                | keyword  | Tag identifying seeded attack scenarios (see below).                |

### Seeded attack scenarios

`labels.scenario` is set on events that belong to one of the three deliberately
planted scenarios. Useful for testing detections.

| `labels.scenario`        | What it represents                                                                  |
| ------------------------ | ----------------------------------------------------------------------------------- |
| `brute_force`            | ~45 failed logins for `olivia.kim` from `193.42.11.4` (Belarus), then a success.    |
| `admin_rdp_anomaly`      | `admin.chen` enables RDP on `WIN-FIN-07`, a host with no prior RDP history.         |
| `vishing_wire_transfer`  | Inbound call to `noah.patel` from a Russian number, followed 18s later by a $48,500 wire. |

### Reserved hosts

`WIN-FIN-07` and `WIN-HR-04` are reserved for scenario-only activity and
should not appear in baseline traffic — they exist so RDP-history-based
detections have a clean signal.
