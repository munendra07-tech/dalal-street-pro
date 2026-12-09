-- Reference data shown in the Mutual Funds and IPO tabs (illustrative figures, not live data).

INSERT INTO mutual_funds (scheme_code,fund_name,fund_house,category,sub_category,current_nav,prev_nav,aum_cr,expense_ratio,rating,returns_1y,returns_3y,returns_5y) VALUES
('INF109K01VQ1','Axis Bluechip Fund - Direct Growth','Axis Mutual Fund','EQUITY','Large Cap',68.42,67.98,32840.00,0.450,5,18.4,14.2,16.8),
('INF204K01U42','Mirae Asset Large Cap Fund - Direct','Mirae Asset','EQUITY','Large Cap',102.18,101.54,38920.00,0.540,5,19.2,15.1,17.4),
('INF174K01LS2','Parag Parikh Flexi Cap - Direct','PPFAS','EQUITY','Flexi Cap',74.82,74.21,54210.00,0.590,5,28.1,20.4,24.8),
('INF200K01RB8','SBI Small Cap Fund - Direct','SBI Mutual Fund','EQUITY','Small Cap',148.64,147.21,24180.00,0.680,4,42.8,24.1,28.6),
('INF179K01BB8','HDFC Nifty 50 Index Fund - Direct','HDFC Mutual Fund','INDEX','Nifty 50',184.21,183.42,12480.00,0.100,4,18.8,13.9,16.2),
('INF277K01ZL8','Aditya Birla SL ELSS Tax Relief 96','Aditya Birla','ELSS','Tax Saving',48.92,48.54,14820.00,0.890,3,16.2,12.8,15.4),
('INF090I01239','Franklin India Prima Fund - Direct','Franklin Templeton','EQUITY','Mid Cap',2184.30,2171.80,12840.00,0.850,4,32.4,18.6,22.1),
('INF194K01C48','Kotak Liquid Fund - Direct','Kotak','LIQUID','Liquid',4284.18,4283.14,42180.00,0.200,5,7.1,6.8,6.9)
ON CONFLICT (scheme_code) DO NOTHING;

INSERT INTO ipos (company_name,ticker,price_band_low,price_band_high,lot_size,issue_size_cr,open_date,close_date,listing_date,listing_price,gmp,subscription_times,status) VALUES
('Ola Electric Mobility','OLAELEC',72,76,195,6145.60,'2024-08-02','2024-08-06','2024-08-09',75.99,22.00,4.27,'LISTED'),
('Bajaj Housing Finance','BAJAJHFL',66,70,214,6560.00,'2024-09-09','2024-09-11','2024-09-16',150.00,62.00,64.21,'LISTED'),
('Swiggy','SWIGGY',371,390,38,11327.43,'2024-11-06','2024-11-08','2024-11-13',412.00,14.00,3.59,'LISTED'),
('Hexaware Technologies','HEXAWARE',674,708,21,8750.00,'2025-02-12','2025-02-14','2025-02-19',745.00,48.00,2.66,'LISTED'),
('Ather Energy','ATHER',304,321,46,2981.00,'2025-04-28','2025-04-30','2025-05-06',297.00,-15.00,1.40,'LISTED'),
('New India Solar Ltd','NISOLAR',180,200,75,1200.00,'2025-06-10','2025-06-12','2025-06-19',NULL,35.00,0.00,'UPCOMING'),
('GreenTech Infra Ltd','GRNTECH',240,260,57,800.00,'2025-06-18','2025-06-20','2025-06-27',NULL,18.00,0.00,'UPCOMING');
