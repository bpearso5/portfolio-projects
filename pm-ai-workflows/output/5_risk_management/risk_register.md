# Risk Register - 2026-01-20

**5 open** · 1 mitigated · 4 critical/high

## Register

| ID | Risk | P | I | Score | Severity | Status | Trend | Owner |
|---|---|---|---|---|---|---|---|---|
| R1 | Resource Capacity Constraint | 5 | 5 | 25 | Critical | Active | rising | Delivery Lead |
| R2 | Schedule Slippage | 5 | 5 | 25 | Critical | Active | rising | Project Manager |
| R3 | Third-party Delivery Delay | 4 | 4 | 16 | High | Mitigated | falling | Vendor Manager |
| R4 | Scope Creep | 5 | 3 | 15 | High | Active | rising | Product Owner |
| R5 | Technical Integration Issue | 4 | 3 | 12 | High | Active | stable | Tech Lead |
| R6 | Budget Overrun | 2 | 4 | 8 | Medium | Monitoring | stable | Finance Partner |

## Probability x Impact matrix

| P \ I | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| **5** | · | · | R4 | · | R1, R2 |
| **4** | · | · | R5 | R3 | · |
| **3** | · | · | · | · | · |
| **2** | · | · | · | R6 | · |
| **1** | · | · | · | · | · |

## Mitigation recommendations

**R1 Resource Capacity Constraint** (Critical, Active)
_Evidence: Two engineers on leave leaves capacity short on the critical path; the team is overallocated again._
- Reallocate resources and adjust workload
- Approve a contractor or de-scope lowest-value items

**R2 Schedule Slippage** (Critical, Active)
_Evidence: Store listing assets delayed; we are behind schedule for the go/no-go._
- Re-plan the critical path and protect the milestone
- Fast-track or parallelise blocked work

**R3 Third-party Delivery Delay** (High, Mitigated)
_Evidence: Vendor sandbox access confirmed and credentials issued._
- Engage supplier and confirm revised timeline
- Agree an escalation contact and fallback option

**R4 Scope Creep** (High, Active)
_Evidence: Another change request from the exec team; scope expanding again._
- Reinforce scope control and change approval
- Run every request through impact analysis (Workflow 4)

**R5 Technical Integration Issue** (High, Active)
_Evidence: Checkout integration failed regression tests again; API error rate is high in staging._
- Run integration test and add contingency
- Add automated regression gate before release

**R6 Budget Overrun** (Medium, Monitoring)
_Evidence: Cloud spend forecast is over budget by 8% after the load tests._
- Review budget and identify cost optimisation
- Re-forecast and agree a spending cap
