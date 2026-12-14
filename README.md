# Monarch for Home Assistant

<!-- ha-marketplace:exclude-start -->
[![Release badge](https://img.shields.io/github/v/release/trooperthorn/ha_int_monarchmoney?style=for-the-badge)](https://github.com/trooperthorn/ha_int_monarchmoney/releases/latest) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://opensource.org/licenses/MIT)
<!-- ha-marketplace:exclude-end -->

**Integration for [Monarch Money](https://www.monarch.com/) in [Home Assistant](https://www.home-assistant.io/)**

Track your Monarch Money data in Home Assistant: account balances, net worth, cash flow, budgets, goals, investments and transactions.

This is a fork of [sanghviharshit/ha-monarchmoney](https://github.com/sanghviharshit/ha-monarchmoney) that stores less, logs less and reads more. It keeps the `monarchmoney` domain, so it replaces the original and cannot be installed beside it. See [What is stored and where](#what-is-stored-and-where) before you install.

## Features

- **Account sensors** - balances grouped by type (Cash, Credit Cards, Investments, Loans, Real Estate, Vehicles, Valuables, etc.)
- **Per-account sensors** - one balance sensor per account, with credit limit, APR and minimum payment where Monarch has them
- **Connection problem sensors** - one per institution login, on when Monarch needs you to reconnect it
- **Budget sensors** *(optional)* - this month's planned, actual and remaining expenses, actual income, and remaining amount per budgeted category
- **Savings goal sensors** *(optional)* - balance, target and progress for each goal that is not archived
- **Recent transactions** *(optional)* - a `monarchmoney.get_transactions` action that returns transactions on request, and an event entity that fires for each new large transaction
- **Net Worth sensor** - total net worth with assets/liabilities breakdown
- **Cash Flow sensor** - monthly savings, income, and expenses with savings rate
- **Income & Expense sensors** - totals with per-category breakdowns
- **Credit Score sensors** *(optional)* - per household member, with score history and change tracking
- **Investment Holdings sensors** *(optional)* - individual securities with price, quantity, cost basis, and gain/loss
- **Recurring Transactions calendar** *(optional)* - upcoming bills and subscriptions as calendar events
- **Refresh button** - manually trigger a data refresh
- **MFA support** - one-time code entry at setup; only a session token is stored, never the password or a TOTP secret

## Installation

Requires Home Assistant 2026.12.0 or newer.

<!-- ha-marketplace:exclude-start -->
### HACS

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=trooperthorn&repository=ha_int_monarchmoney&category=integration)

1. Use the button above, or in HACS open the menu, choose **Custom repositories**, and add `https://github.com/trooperthorn/ha_int_monarchmoney` with the type **Integration**.
2. Download **Monarch**.
3. Restart Home Assistant.

### Manual

1. Copy the `custom_components/monarchmoney` folder from the latest release into your Home Assistant `custom_components` directory.
2. Restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

### Coming from the original integration

The supported path is to remove the original and set this fork up fresh. Entity unique IDs here are built from a Monarch account ID, where the original used your email address, so the entities are new ones.

1. Under **Settings > Devices & Services**, delete the existing Monarch entry.
2. Remove the original integration (in HACS, or delete its `custom_components/monarchmoney` folder) and restart.
3. Install this fork and set it up.

An entry left over from the original is still migrated on load: its stored password and MFA secret are deleted and only the session token is kept.

## Setup

1. Go to **Settings > Devices & Services > Add Integration**.
2. Search for **Monarch** and follow the prompts.
3. Log in with your Monarch Money email and password. If MFA is enabled, you'll be prompted for your code. The integration keeps only the session token Monarch returns; when Monarch stops accepting it, Home Assistant asks you to log in again.

## Configuration

After setup, go to the integration's **Options** to configure:

| Option | Default | Description |
|---|---|---|
| Scan interval (minutes) | 60 (1hr) | How often to poll Monarch's API (60, 120, 240, 360, 720, 1440) |
| Timeout (seconds) | 30 | API request timeout (10, 15, 30, 45, 60) |
| Account sensors | On | Per-account balance sensors and per-institution connection problem sensors |
| Credit score | Off | Enable credit score sensors |
| Investment holdings | Off | Enable per-security holding sensors |
| Aggregated holdings | Off | Enable aggregated investment holdings across accounts |
| Recurring transactions | Off | Enable recurring transactions calendar |
| Budgets | Off | Enable budget sensors for the current month |
| Savings goals | Off | Enable a sensor per savings goal |
| Recent transactions | Off | Enable the `get_transactions` action and the large transaction event |
| Recent transactions to fetch | 25 | How many of the newest transactions each poll looks at (1 to 100) |
| Large transaction minimum amount | 100 | The event fires for new transactions at or above this amount, ignoring sign |

## Transactions in automations

Both of these need the **Recent transactions** option.

The `monarchmoney.get_transactions` action returns transactions without storing them. All fields are optional; `start_date` and `end_date` go together.

```yaml
action: monarchmoney.get_transactions
data:
  limit: 10
  start_date: "2026-12-01"
  end_date: "2026-12-14"
  search: "market"
response_variable: result
```

`result.transactions` is a list, newest first, of `id`, `date`, `amount`, `merchant`, `category`, `account` and `pending`.

The `event.monarch_large_transaction` entity fires for each new transaction whose amount, ignoring sign, is at least the configured minimum. The same seven fields are its event data.

```yaml
triggers:
  - trigger: state
    entity_id: event.monarch_large_transaction
conditions:
  - condition: template
    value_template: "{{ not trigger.to_state.attributes.pending }}"
actions:
  - action: notify.notify
    data:
      message: >-
        {{ trigger.to_state.attributes.merchant }}:
        {{ trigger.to_state.attributes.amount }}
```

The transactions present when Home Assistant starts are taken as already seen. Transactions that arrive while Home Assistant is down, or more of them between two polls than the configured count, are not reported.

## What is stored and where

Monarch has no official API. This integration uses the web app's private API through the [monarchmoneycommunity](https://github.com/bradleyseanf/monarchmoneycommunity) library, and Monarch can change or block it without notice.

| What | Where | Notes |
|---|---|---|
| Session token | `.storage/core.config_entries`, and so every Home Assistant backup | The only credential kept. Monarch has no read-only or scoped tokens: this token can do everything your login can, including changing and deleting data. Treat backups accordingly. |
| Email address | The config entry title | Shown in the UI. It is not part of any entity ID or unique ID. |
| Password, MFA code | Memory, during the login form only | Never written to disk. There is no automatic re-login; when Monarch rejects the token, Home Assistant asks you to log in again. |
| Balances, account and institution names, budget and goal amounts, credit scores | Entity states and attributes, and so the recorder database | This is how Home Assistant keeps history. Leave an option off, or exclude entities from the recorder, for anything you do not want kept. |
| Transaction details | The last large transaction's seven fields, on the event entity | Off by default. Notes, tags and attachments are never kept. |
| Logs | The Home Assistant log | Error lines carry the exception class only. No payloads, names, IDs or balances are logged by this integration, at any level. Debug logging for the `gql` library does print full requests and responses; do not enable it for a log you plan to share. |
| Diagnostics download | A file you choose to download | Counts and types only. The token, email and account ID are redacted, and no names or amounts are included. |

What this integration sends to Monarch: your login once, then read queries, plus the account refresh request when you press **Refresh Accounts**. It never calls the library's create, update or delete operations.

To revoke access, change your Monarch password or sign out other sessions in Monarch, then delete the integration entry.

Report security problems as described in [SECURITY.md](SECURITY.md).

## Screenshots

A multi-tab dashboard built with [Bubble Card](https://github.com/Clooos/Bubble-Card), [mini-graph-card](https://github.com/kalkih/mini-graph-card), and [sankey-chart-card](https://github.com/MindFreeze/ha-sankey-chart). Numbers in screenshots are blurred for privacy.

### Overview (tablet)

<img src="screenshots/01-overview-tablet.png" alt="Overview tablet view" width="900">

### Net Worth Breakdown (sankey)

<img src="screenshots/02-net-worth-sankey.png" alt="Net Worth Sankey" width="900">

### Mobile tabs

<p>
  <img src="screenshots/04-assets-tab.png" alt="Assets" width="220">
  <img src="screenshots/05-debts-tab.png" alt="Debts" width="220">
  <img src="screenshots/06-credit-tab.png" alt="Credit" width="220">
  <img src="screenshots/07-trends-tab.png" alt="Trends" width="220">
  <img src="screenshots/08-bills-tab.png" alt="Bills" width="220">
</p>

### Account sensors

<img src="screenshots/03-account-sensors.png" alt="Account sensors list" width="380">

A working dashboard YAML using these cards is in [`examples/bubble-card-dashboard.yaml`](examples/bubble-card-dashboard.yaml). It expects the `monarch_credit_score_*` entities to match your household member names; rename them as needed.

## Credits

- [sanghviharshit/ha-monarchmoney](https://github.com/sanghviharshit/ha-monarchmoney), the integration this is forked from
- [monarchmoneycommunity](https://github.com/bradleyseanf/monarchmoneycommunity) (forked from [monarchmoney](https://github.com/hammem/monarchmoney))
- Dashboard examples use [Bubble Card](https://github.com/Clooos/Bubble-Card), [mini-graph-card](https://github.com/kalkih/mini-graph-card), and [sankey-chart-card](https://github.com/MindFreeze/ha-sankey-chart)
