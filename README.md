Algorithmic Trading Platform

A multi-component automated trading ecosystem designed to analyze financial markets, generate algorithmic trading signals, distribute signals to licensed subscribers, and execute trades automatically across MetaTrader 5 accounts.

The platform consists of four interconnected components: a Laravel API backend, a Python-based market analyzer, an MQL5 Expert Advisor (EA), and a frontend application.

The system follows a modular architecture in which market analysis, business logic, signal distribution, and trade execution operate as independent components communicating through defined API contracts.

The project was developed with a strong emphasis on automation, scalability, reliability, risk management, and maintainability.

Project Architecture

The platform is divided into four major components:

1. Backend — Laravel API

The backend serves as the central infrastructure and business logic layer of the entire ecosystem.

Built with Laravel 13 and MySQL, it manages subscribers, subscription billing, account licensing, trading signals, administrative operations, and communication between the Python analyzer and MQL5 Expert Advisor.

Core functionalities:

- Subscription and Billing Management: Implements a subscription-based licensing model with configurable pricing, free trials, account-slot management, subscription renewals, proration, and recurring payments through Paystack.
- Multi-Account Licensing: Supports subscribers operating multiple MetaTrader 5 accounts under a single subscription, with independent licensing and execution tracking for each account.
- Signal Management and Distribution: Receives trading signals from the Python analyzer, manages signal lifecycles, distributes eligible signals to licensed accounts, and tracks individual delivery and execution statuses.
- Trading Configuration: Provides administrative controls for configuring trading parameters, entry preferences, risk restrictions, supported instruments, and signal distribution settings.
- EA Authentication: Implements a dedicated authentication mechanism for Expert Advisors using license keys and account-specific tokens rather than conventional browser-based authentication.
- Abuse Detection: Implements IP geolocation-based monitoring to identify suspicious geographical changes in licensed account access and automatically suspend potentially compromised accounts.
- Administrative Audit Logging: Tracks administrative modifications through model observers, providing an auditable record of important platform operations.
- Automated Notifications: Integrates Resend for transactional emails and administrative alerts, including subscription notifications, account suspension alerts, and analyzer feed-health notifications.
- Background Processing: Uses Redis queues and scheduled Laravel commands to handle asynchronous operations, subscription renewals, signal expiration, and system monitoring.

Technology stack:

- PHP / Laravel 13
- MySQL
- Redis (queues and caching)
- Laravel Sanctum
- Paystack API
- Resend API
- MaxMind GeoLite2
- RESTful API architecture

2. Analyzer — Python Market Analysis Engine

The analyzer is the intelligence and market-analysis component of the platform.

It is responsible for processing market data, evaluating trading opportunities, applying a multi-timeframe trading strategy, and producing structured trading signals for consumption by the backend.

It operates independently of the execution layer, allowing trading logic to evolve without requiring modifications to the Expert Advisor.

Core analytical capabilities:

- Multi-Timeframe Market Analysis: Implements a hierarchical Daily → 4-Hour → 1-Hour analysis process to evaluate market conditions and identify potential trading opportunities.
- Point of Interest (POI) Detection: Identifies and evaluates relevant price zones and market structures used to establish potential entry opportunities.
- Market State Derivation: Uses shared strategy logic to derive pair-specific market states and guide subsequent analytical decisions.
- QMR Entry Model: Implements the QMR entry methodology as one of the supported trading models.
- SBR/RBS Entry Models: Supports additional entry methodologies based on the configured entry-model preference for each trading instrument.
- SCOB Logic: Implements SCOB-related analysis, including add-on entry opportunities and associated stacking-risk restrictions.
- Configurable Strategy Parameters: Supports adjustable analytical parameters, including POI tolerance, zone-width multipliers, POI lookback periods, stop-loss buffers, and risk-related restrictions.
- Backend Integration: Communicates with the Laravel backend to retrieve platform configurations and deliver generated trading signals.

Historical Backtesting Engine

The analyzer also includes a dedicated backtesting engine that evaluates the same underlying strategy implementation against historical market data.

Rather than maintaining a separate implementation of the trading strategy, the backtester consumes the analyzer's existing strategy logic. This ensures that historical simulations and live analysis use the same underlying decision-making rules.

Its capabilities include:

- Historical market-data retrieval through MetaTrader 5 terminals.
- Multi-timeframe historical simulations using Daily, 4H, and 1H candles.
- On-demand retrieval of M5 candles for detailed trade-outcome simulation.
- Trade-entry, pending-order fill, stop-loss, and take-profit simulation.
- QMR, SBR/RBS, and SCOB entry-model performance comparisons.
- Configurable spread, slippage, and hypothetical trade-risk assumptions.
- Parameter sweeps for evaluating different strategy configurations.
- Per-instrument and aggregate performance reporting.
- Trade-by-trade CSV exports.
- HTML reports containing performance metrics and equity-curve visualizations.

Performance evaluation includes win rate, average R-multiple, cumulative R, maximum drawdown, and entry-model breakdowns.

The backtesting architecture also incorporates historical-data caching to reduce repeated MetaTrader 5 requests and improve subsequent simulation runs.

Technology stack:

- Python
- MetaTrader 5 integration
- Pandas
- Matplotlib
- Historical market-data processing
- Strategy simulation and performance analytics

3. SignalCopier EA — MQL5 Automated Execution Engine

The SignalCopier is an MQL5 Expert Advisor designed to execute trading signals generated by the Python analyzer.

It acts as the execution and risk-management layer of the platform. It does not implement its own trading strategy or independently identify market opportunities. Instead, it retrieves approved signals from the Laravel backend and executes them according to each subscriber's account configuration.

Each subscriber's MetaTrader 5 account operates its own EA instance.

Core functionalities:

- Backend Communication: Communicates with the Laravel API through authenticated HTTP requests to retrieve pending signals and report execution statuses.
- Account Authentication: Uses subscriber-specific license keys and account tokens to authenticate each trading account.
- Automated Trade Execution: Processes received signals and places corresponding market or pending orders.
- Risk-Based Position Sizing: Supports fixed-lot and percentage-based position sizing.
- Risk-Cap Enforcement: Calculates aggregate exposure across EA-managed positions and enforces configured risk restrictions.
- Broker Symbol Resolution: Maps canonical trading instruments to broker-specific MetaTrader 5 symbol names, accounting for supported prefixes and suffixes.
- Trade Lifecycle Tracking: Reports trade acknowledgements, failed placements, stop-loss closures, take-profit closures, and manual or external position closures to the backend.
- Persistent Local State: Implements an SQLite-backed trade ledger to preserve signal and trade information across terminal restarts and unexpected interruptions.
- Crash Recovery: Uses persistent local records to recover pending execution and acknowledgement operations after interruptions.
- On-Chart Monitoring: Provides a graphical status panel displaying relevant EA operational information.

The EA also includes a custom JSON parsing and serialization implementation, HTTP communication wrappers, symbol mapping utilities, and modular position-sizing logic.

Technology stack:

- MQL5
- MetaTrader 5
- SQLite
- HTTP / WebRequest
- REST API integration
- Custom JSON parsing and serialization

4. Frontend — User Interface

The frontend is the presentation layer of the platform, providing the user-facing interface through which subscribers and administrators interact with the trading ecosystem.

It complements the backend API by exposing the platform's functionality through a graphical interface.

Note: The frontend is part of the overall four-component platform architecture but was not among the components I developed.

---

System Integration and Data Flow

The platform's components operate independently while maintaining a coordinated workflow.

The general operational flow is:

1. Market Data Acquisition: The Python analyzer connects to MetaTrader 5 terminals to retrieve market data for supported trading instruments.
2. Market Analysis: The analyzer evaluates market conditions using its multi-timeframe strategy and identifies potential trading opportunities.
3. Signal Generation: Valid trading opportunities are converted into structured trading signals.
4. Backend Submission: Generated signals are submitted to the Laravel backend through authenticated API endpoints.
5. Signal Distribution: The backend evaluates subscriber eligibility, account licensing, distribution settings, and applicable trading restrictions before making signals available.
6. Signal Retrieval: Each licensed EA instance periodically polls the backend for pending signals.
7. Trade Execution: The EA calculates the appropriate position size, validates applicable risk restrictions, and executes the trade through MetaTrader 5.
8. Execution Reporting: The EA reports execution acknowledgements and subsequent trade-status changes to the backend.
9. Centralized Tracking: The backend maintains signal-delivery records and trade logs for administrative monitoring and subscriber-related operations.

This separation of responsibilities allows the analytical engine, backend infrastructure, and execution client to evolve independently without tightly coupling their internal implementations.

Engineering and Architectural Considerations

Several architectural decisions were made to address practical challenges associated with automated trading systems.

Separation of Concerns

Market analysis, subscription management, signal distribution, and trade execution are implemented as separate components. This reduces coupling and makes individual components easier to maintain, test, and extend.

Multi-Account Execution Architecture

The system supports multiple licensed trading accounts per subscriber. Signal delivery and execution tracking are maintained at the individual licensed-account level rather than relying solely on subscriber-level records.

Persistent Execution State

The EA maintains a local SQLite ledger because signal delivery is not automatically repeated by the backend. This provides a persistent record of received signals and outstanding execution operations, supporting recovery after interruptions.

Dynamic Signal Eligibility

Signal creation and signal-delivery eligibility are deliberately separated. Subscriber preferences and administrative distribution restrictions are evaluated when the EA requests pending signals, allowing configuration changes to take effect without recreating existing delivery records.

Shared Strategy Implementation

The backtesting engine consumes the same strategy implementation used by the live analyzer. This avoids maintaining separate versions of the trading logic and provides a more consistent foundation for evaluating strategy configurations.

Configurable Risk Management

Risk-related restrictions are implemented across the system, from subscriber-level trading configurations in the backend to position sizing and aggregate exposure enforcement in the EA.

Asynchronous Processing

Redis-backed queues and scheduled jobs handle operations that should not block normal API requests, including notifications, recurring billing, and periodic system maintenance.

Development Approach and AI-Assisted Engineering

The development of this project involved working across multiple programming languages, frameworks, APIs, and execution environments.

It demonstrates practical experience with AI-assisted software engineering workflows, particularly in the development and integration of complex, multi-component applications.

The project involves engineering tasks such as:

- Translating software requirements into modular implementation plans.
- Designing database schemas, API contracts, and component interactions.
- Implementing backend business logic and authentication mechanisms.
- Developing algorithmic trading and historical simulation logic.
- Working with AI coding tools and language models during software development.
- Debugging cross-component integration issues.
- Reviewing AI-generated code, validating implementation decisions, and refining solutions.
- Designing testable software components and maintaining consistency across independent services.
- Investigating performance, reliability, and execution-state management challenges.

The project provides a practical example of applying AI-assisted development to real software engineering problems rather than limiting AI usage to isolated code generation or simple scripting tasks.

Project Technologies at a Glance

Component| Technologies
Backend| PHP, Laravel 13, MySQL, Redis
Analyzer| Python, MetaTrader 5, Pandas, Matplotlib
Backtesting| Python, Historical Data Processing, Strategy Simulation
Expert Advisor| MQL5, MetaTrader 5, SQLite
Authentication| Laravel Sanctum, License-Based EA Authentication
Payments| Paystack API
Email| Resend API
Geolocation| MaxMind GeoLite2
Communication| REST APIs, HTTP, JSON

Project Scope

I was responsible for the development of three of the platform's four major components:

- Laravel API Backend
- Python Market Analyzer and Backtesting Engine
- MQL5 SignalCopier Expert Advisor

The frontend application is part of the overall platform but was developed outside my scope of contribution.

Project focus: Algorithmic Trading, AI-Assisted Software Engineering, Backend Development, Python Development, Financial Market Analysis, Automated Trading, API Integration, Software Architecture, and Risk Management.