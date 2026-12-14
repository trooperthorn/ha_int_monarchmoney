# Monarch for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/integration) [![Release badge](https://img.shields.io/github/v/release/sanghviharshit/ha-monarchmoney?style=for-the-badge)](https://github.com/sanghviharshit/ha-monarchmoney/releases/latest) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://opensource.org/licenses/MIT)

**Integration for [Monarch Money](https://www.monarchmoney.com/referral/craudhiyod) in [Home Assistant](https://www.home-assistant.io/)**

Track all your Monarch Money financial data - account balances, net worth, cash flow, investments, and more - directly in Home Assistant.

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

### HACS (Recommended)

1. In HACS, go to **Integrations** and click **+**.
2. Search for **Monarch** and install.
3. Restart Home Assistant.

### Manual

1. Copy the `custom_components/monarchmoney` folder to your Home Assistant `custom_components` directory.
2. Restart Home Assistant.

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

## Planned

- [ ] Optional sensors for recent transactions (configurable count)

## Credits

- [monarchmoneycommunity](https://github.com/bradleyseanf/monarchmoneycommunity) (forked from [monarchmoney](https://github.com/hammem/monarchmoney))
- Dashboard examples use [Bubble Card](https://github.com/Clooos/Bubble-Card), [mini-graph-card](https://github.com/kalkih/mini-graph-card), and [sankey-chart-card](https://github.com/MindFreeze/ha-sankey-chart)
