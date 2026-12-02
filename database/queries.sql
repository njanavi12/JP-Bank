-- =====================================================================
-- JP Bank - DBMS demonstration queries (run in DB Browser for SQLite or:
--   sqlite3 db.sqlite3 < database/queries.sql )
-- =====================================================================

-- 1. JOIN: every account with its login user
SELECT a.account_number, a.customer_name, a.account_type, a.balance, u.username
FROM djangoapp_bankaccount a
LEFT JOIN auth_user u ON u.id = a.owner_id
ORDER BY a.balance DESC;

-- 2. GROUP BY + HAVING: account types holding more than Rs 20,000 in total
SELECT account_type, COUNT(*) AS accounts, SUM(balance) AS total_balance, ROUND(AVG(balance),2) AS avg_balance
FROM djangoapp_bankaccount
GROUP BY account_type
HAVING SUM(balance) > 20000;

-- 3. Statement for one account (running balance is stored in balance_after)
SELECT created_at, txn_type, description, amount, balance_after
FROM djangoapp_transaction
WHERE account_id = 1
ORDER BY created_at DESC, id DESC;

-- 4. Credits vs debits per account (CASE inside aggregate)
SELECT a.account_number,
       SUM(CASE WHEN t.txn_type IN ('OPENING','DEPOSIT','TRANSFER_IN','LOAN_CREDIT') THEN t.amount ELSE 0 END) AS total_in,
       SUM(CASE WHEN t.txn_type IN ('WITHDRAW','TRANSFER_OUT','LOAN_EMI')           THEN t.amount ELSE 0 END) AS total_out
FROM djangoapp_bankaccount a
JOIN djangoapp_transaction t ON t.account_id = a.id
GROUP BY a.id;

-- 5. Subquery: customers whose balance is above the bank-wide average
SELECT customer_name, balance FROM djangoapp_bankaccount
WHERE balance > (SELECT AVG(balance) FROM djangoapp_bankaccount);

-- 6. Loan portfolio: outstanding EMIs per active loan (multi-table join)
SELECT l.id, a.customer_name, l.loan_type, l.principal, l.emi,
       l.tenure_months - l.emis_paid AS emis_left,
       (l.tenure_months - l.emis_paid) * l.emi AS amount_left
FROM djangoapp_loan l JOIN djangoapp_bankaccount a ON a.id = l.account_id
WHERE l.status = 'APPROVED';

-- 7. Integrity check: stored balance must equal opening + credits - debits (should return 0 rows)
SELECT a.id, a.balance AS stored,
       COALESCE(SUM(CASE WHEN t.txn_type IN ('OPENING','DEPOSIT','TRANSFER_IN','LOAN_CREDIT') THEN t.amount ELSE -t.amount END),0) AS computed
FROM djangoapp_bankaccount a LEFT JOIN djangoapp_transaction t ON t.account_id = a.id
GROUP BY a.id
HAVING ROUND(stored,2) <> ROUND(computed,2);

-- 8. Today's debit total per account (used for the Rs 50,000 daily limit)
SELECT account_id, SUM(amount) AS debited_today
FROM djangoapp_transaction
WHERE txn_type IN ('WITHDRAW','TRANSFER_OUT') AND date(created_at) = date('now')
GROUP BY account_id;

-- 9. VIEW: handy customer summary
DROP VIEW IF EXISTS v_customer_summary;
CREATE VIEW v_customer_summary AS
SELECT u.id AS user_id, u.username, COUNT(DISTINCT a.id) AS accounts, COALESCE(SUM(a.balance),0) AS total_balance,
       (SELECT COUNT(*) FROM djangoapp_loan l JOIN djangoapp_bankaccount x ON x.id = l.account_id
         WHERE x.owner_id = u.id AND l.status = 'APPROVED') AS active_loans
FROM auth_user u LEFT JOIN djangoapp_bankaccount a ON a.owner_id = u.id
GROUP BY u.id;
SELECT * FROM v_customer_summary;

-- 10. TRIGGER: database-level safety net - never allow a negative balance
DROP TRIGGER IF EXISTS trg_no_negative_balance;
CREATE TRIGGER trg_no_negative_balance
BEFORE UPDATE OF balance ON djangoapp_bankaccount
WHEN NEW.balance < 0
BEGIN
  SELECT RAISE(ABORT, 'Balance cannot become negative');
END;

-- 11. TRANSACTION (ACID): money transfer written by hand - this is what services.transfer() does in Python
-- BEGIN;
--   UPDATE djangoapp_bankaccount SET balance = balance - 500 WHERE account_number = 'JP...sender';
--   UPDATE djangoapp_bankaccount SET balance = balance + 500 WHERE account_number = 'JP...receiver';
-- COMMIT;   -- or ROLLBACK; if any step fails

-- ===================== NEW MODULES (migration 0003) =====================
-- 12. Live offers (not expired, active, already started)
SELECT title, category, expiry_date FROM djangoapp_offer
WHERE is_active = 1 AND start_date <= DATE('now') AND expiry_date >= DATE('now') ORDER BY expiry_date;

-- 13. Card applications waiting for a card manager, with the customer and card
SELECT a.id, p.name AS card, b.customer_name, a.annual_income, a.status
FROM djangoapp_cardapplication a JOIN djangoapp_cardproduct p ON p.id = a.product_id
JOIN djangoapp_bankaccount b ON b.id = a.account_id WHERE a.status IN ('PENDING','REVIEW');

-- 14. Reward points balance per customer (ledger is append-only)
SELECT u.username, SUM(l.points) AS balance FROM djangoapp_rewardledger l JOIN auth_user u ON u.id = l.user_id GROUP BY u.id;

-- 15. Active deposits with maturity amount, grouped by FD / RD
SELECT s.kind, COUNT(*) AS deposits, SUM(d.amount) AS amount, SUM(d.maturity_amount) AS maturity_value
FROM djangoapp_depositapplication d JOIN djangoapp_depositscheme s ON s.id = d.scheme_id WHERE d.status = 'ACTIVE' GROUP BY s.kind;

-- 16. Support tickets by status
SELECT status, COUNT(*) FROM djangoapp_contactmessage GROUP BY status;

-- 17. Staff and their roles (RBAC = auth groups)
SELECT u.username, g.name AS role FROM auth_user u JOIN auth_user_groups ug ON ug.user_id = u.id JOIN auth_group g ON g.id = ug.group_id ORDER BY g.name;
