# Data quality report (run 2026-12-17 20:27 UTC)

| dataset | rule | checked | failed | pass rate |
|---|---|---:|---:|---:|
| orders | id_not_null | 476 | 0 | 100.00% |
| orders | total_not_negative | 476 | 0 | 100.00% |
| orders | status_known | 476 | 0 | 100.00% |
| orders | created_at_not_null | 476 | 0 | 100.00% |
| orders | duplicate_key | 476 | 0 | 100.00% |
| order_lines | qty_positive | 2558 | 0 | 100.00% |
| order_lines | price_not_negative | 2558 | 0 | 100.00% |
| order_lines | product_id_not_null | 2558 | 0 | 100.00% |
| order_lines | duplicate_key | 2558 | 0 | 100.00% |
| payments | amount_not_negative | 416 | 0 | 100.00% |
| payments | status_known | 416 | 0 | 100.00% |
| payments | duplicate_key | 416 | 0 | 100.00% |
| catalog | name_min_3_chars | 247 | 0 | 100.00% |
| catalog | price_positive | 247 | 0 | 100.00% |
| catalog | category_not_null | 247 | 0 | 100.00% |
| catalog | kcal_plausible | 247 | 0 | 100.00% |
| catalog | sugars_plausible | 247 | 0 | 100.00% |
| catalog | nutriscore_a_to_e | 247 | 0 | 100.00% |
| catalog | duplicate_key | 247 | 0 | 100.00% |
| events | event_id_not_null | 446 | 0 | 100.00% |
| events | status_known | 446 | 0 | 100.00% |
| events | total_not_negative | 446 | 0 | 100.00% |
| events | ts_not_null | 446 | 0 | 100.00% |
| events | duplicate_key | 446 | 0 | 100.00% |
| instacart_orders | hour_0_23 | 50053 | 0 | 100.00% |
| instacart_orders | dow_0_6 | 50053 | 0 | 100.00% |
| instacart_orders | user_id_not_null | 50053 | 0 | 100.00% |
| instacart_orders | duplicate_key | 50053 | 0 | 100.00% |
| instacart_order_lines | product_id_not_null | 486860 | 0 | 100.00% |
| instacart_order_lines | reordered_0_or_1 | 486860 | 0 | 100.00% |
| instacart_order_lines | duplicate_key | 486860 | 0 | 100.00% |
