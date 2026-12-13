# Where every number comes from

Rule: a figure is copied from a published statement or a published case, with its publisher
and its date. A field the source does not state is left unstated. Nothing is estimated.

## 1. Bank complaints and refunds

Source: Access Bank Plc, audited consolidated and separate financial statements for the year
ended 31 December 2025, section "Customer complaints and feedback", Naira table.
URL: https://www.accessbankplc.com/access/media/documents/Access-Bank-December-2025-FS-Nigeria.pdf

FY2025, as printed:
- complaints received: 3,055,829
- amount claimed by customers: N424,095,956,059
- amount refunded: N1,034,745,146

What this means: 0.24 per cent of the claimed value was refunded. The rest was resolved
without a refund, or found not to be owed.

What this does NOT mean:
- These are consumer complaints of every kind, card and transfer and account together. The
  statement does not split them by product, so this table cannot be read as "card debits".
- "Claimed" is what customers said was taken. It is not proven loss and not proven fraud.
- A resolved complaint is not a refund. Only the refund column is money paid back.

## 2. The CBN consumer desk

Source: CBN Financial Stability Report, December 2025 edition.
URL: https://www.cbn.gov.ng/Out/2026/FPRD/FSR%20DECEMBER%202025%20EDITION%20-%20FINAL%201.07.2026.pdf

H2 2025, as printed:
- complaints received by the CBN consumer protection department: 12,425
- value claimed: about N13,600,000,000
- value refunded: about N10,280,000,000, or 75.59 per cent of claims
- electronic and card complaints: 4,553, or 36.64 per cent of the total, the largest group
- fraud complaints: 3,514, or 28.28 per cent

Cross-check, wider scope: CBN Annual Report 2025, section 2.4.12, reports 23,129 complaints
for the full year, N40.61bn claimed and N19.12bn refunded. The two documents cover different
periods and different scopes, so they are shown separately and never added together.

## 3. The thirteen cases

Source: published press reports, one row per case in `data/cases.csv`, with publisher, date
and link. Each story states the person, the bank, the amount, the date it was reported and
the outcome. Where a story does not state a date or a refund, the field is "not stated" and
the clock treats that stage as open.

The clock applies the CBN timelines to those stated facts:
- acknowledgement: within 24 hours
- a disputed POS or web payment: resolved within 48 hours
- two weeks at the bank before escalation to the CBN consumer protection department
- excess charges and loans: 30 days

Sources for the rules:
- CBN Guidelines on Operations of Electronic Payment Channels in Nigeria, 2020, section 3.10
  and 4.9: https://www.cbn.gov.ng/Out/2020/CCD/Reviewed%20and%20Approved%20Guidelines%20on%20Operations%20of%20Electronic%20Payment%20Channels%20in%20Nigeria%202020.pdf
- CBN circular reducing chargeback periods, effective 8 June 2020:
  https://www.cbn.gov.ng//Out/2020/CCD/Circular%20on%20reduction%20of%20chargeback%20period%20for%20ATM%20POS%20and%20WEB%20transactions.pdf
- CBN Consumer Protection Regulations 2019, section 6.3:
  https://www.cbn.gov.ng/Out/2019/CCD/CBN%20Consumer%20Protection%20Regulations.pdf
- CBN complaints page: https://www.cbn.gov.ng/supervision/cpdcomgt.html

## 4. What the clock is not

It is not a record of every dispute in Nigeria, and it does not claim to be. It is thirteen
published cases measured against the published deadlines. The industry totals come from the
CBN and from the banks, quoted as printed.

## 5. Where the guard sits, in industry terms

- The CBN and NIBSS run the Industry Dispute Resolution System (IDRS), live from 1 March 2024
  for ATM, POS and web card disputes. It is the referee after money has moved.
  https://www.cbn.gov.ng//Out/2024/CCD/IDRS%20NOTIFICATION%20OF%20GO-LIVE%20DATE_21022024170605.pdf
- NIBSS Direct Debit is a national mandate library for debiting bank accounts after consent.
  It protects the biller's collection, not the cardholder.
  https://nibss-plc.com.ng/nibss-direct-debit-ndd
- The guard here is the step before both: it answers the authorisation request, so a charge
  with no mandate, above the cap, over the count or after the end date never reaches the
  dispute stage at all.
