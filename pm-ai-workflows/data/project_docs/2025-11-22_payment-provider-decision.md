# Payment Provider Decision
Project: Atlas Mobile App
Date: 2025-11-22

## Decision
We decided to integrate PayCo rather than build our own payment processing. PayCo hosts the card form, which keeps us out of PCI-DSS scope.

## Alternatives considered
Building in-house would give more control but add roughly 12 weeks and a compliance audit. A second vendor, QuickPay, had weaker mobile SDK support.

## Rationale
The approved choice protects the launch date and reduces security risk. Revisit if transaction fees exceed 3% of revenue.
