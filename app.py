from flask import Flask, render_template, request, url_for, make_response, flash, redirect, Response, session
from flask_sqlalchemy import SQLAlchemy 
from datetime import date, datetime 
from sqlalchemy import func, extract

import requests

from vnstock.api.quote import Quote
import pandas as pd

from datetime import date, timedelta, datetime
from vnstock.api.quote import Quote
import pandas as pd

DEFAULT_RATES = {
    "gold": 7.5,
    "saving": 6.0,
    "usd": 2.0,
    "cash": 0.0,
    # Các mã cổ phiếu nằm trong danh mục stocks
    "FPT": 22.5,
    "MWG": 14.0,
    "VCB": 16.5,
    "HPG": 12.0,
    "VNM": 6.5
}

def get_live_stock_prices(tickers):
    """
    Sử dụng .history() lấy giá đóng cửa mới nhất (VCI/KBS dự phòng).
    Trả về dict dạng: {'VNM': 68500.0, 'FPT': 135000.0}
    """
    prices = {}
    # Bộ giá phòng vệ tối thượng nếu mất mạng hoặc API của cả 2 bên sập
    default_backups = {"FPT": 132000.0, "MWG": 64000.0, "VCB": 92000.0, "HPG": 27000.0, "VNM": 68000.0}
    
    if not tickers:
        return prices

    # Tính khoảng ngày bao quát ngày nghỉ cuối tuần
    end_date = date.today()
    start_date = end_date - timedelta(days=5)
    start_str = start_date.strftime('%Y-%m-%d')
    end_str = end_date.strftime('%Y-%m-%d')

    for source in ['VCI', 'KBS']:
        try:
            for ticker in tickers:
                ticker_upper = ticker.upper().strip()
                q = Quote(symbol=ticker_upper, source=source)
                df = q.history(start=start_str, end=end_str)
                
                if df is not None and not df.empty:
                    raw_close = df.iloc[-1]['close']
                    # Đồng bộ về đơn vị VND thực tế (Float) cho trường price của bạn
                    prices[ticker_upper] = float(raw_close) * 1000 if raw_close < 1000 else float(raw_close)
                else:
                    prices[ticker_upper] = default_backups.get(ticker_upper, 50000.0)
            return prices # Trả về kết quả nếu nguồn này chạy mượt
        except Exception as e:
            print(f"⚠️ Nguồn {source} lỗi: {e}. Đang thử nguồn tiếp theo...")
            continue

    # Nếu tất cả các nguồn đều lỗi
    return {t.upper().strip(): default_backups.get(t.upper().strip(), 50000.0) for t in tickers}

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = 'sqlite:///finance.db' 
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
app.secret_key = "secret123"

class Income(db.Model): 
    id = db.Column(db.Integer, primary_key = True) 
    description = db.Column(db.String(120), nullable = False) 
    amount = db.Column(db.Float, nullable = False) 
    category = db.Column(db.String(50), nullable = False) 
    date = db.Column(db.Date, nullable = False, default = date.today)

class Expense(db.Model): 
    id = db.Column(db.Integer, primary_key = True) 
    description = db.Column(db.String(120), nullable = False) 
    amount = db.Column(db.Float, nullable = False) 
    category = db.Column(db.String(50), nullable = False) 
    date = db.Column(db.Date, nullable = False, default = date.today)

class AssetAllocation(db.Model):
    __tablename__ = 'asset_allocation'
    id = db.Column(db.Integer, primary_key=True)
    asset_key = db.Column(db.String(50), unique=True, nullable=False) # stocks, saving, cash, gold, usd
    asset_name = db.Column(db.String(100), nullable=False)
    target = db.Column(db.Float, default=0.0)
    current_allocation = db.Column(db.Float, default=0.0)
    current_amount = db.Column(db.Float, default=0.0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class StockAllocation(db.Model):
    __tablename__ = 'stock_allocation'
    id = db.Column(db.Integer, primary_key=True)
    ticker = db.Column(db.String(10), unique=True, nullable=False) # FPT, MWG, VCB...
    price = db.Column(db.Float, nullable=False)
    amount = db.Column(db.Float, default=0.0)
    shares = db.Column(db.Integer, default=0)
    allocation = db.Column(db.Float, default=0.0)
    target = db.Column(db.Float, default=20.0) # Mục tiêu mặc định 20%
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

with app.app_context():
    db.create_all()
    # Seed AssetAllocation
    if AssetAllocation.query.count() == 0:
        default_assets = [
            AssetAllocation(asset_key="stocks", asset_name="Stocks"),
            AssetAllocation(asset_key="saving", asset_name="Saving"),
            AssetAllocation(asset_key="gold", asset_name="Gold"),
            AssetAllocation(asset_key="usd", asset_name="USD"),
            AssetAllocation(asset_key="cash", asset_name="Cash"),
        ]

        db.session.add_all(default_assets)

    # Seed StockAllocation
    if StockAllocation.query.count() == 0:
        default_stocks = [
            StockAllocation(ticker="FPT", price=132000),
            StockAllocation(ticker="MWG", price=64000),
            StockAllocation(ticker="VCB", price=92000),
            StockAllocation(ticker="HPG", price=27000),
            StockAllocation(ticker="VNM", price=68000),
        ]

        db.session.add_all(default_stocks)

    db.session.commit()

@app.route("/")
def home():
    print("🏠 [HOME] Đồng bộ giá từ API VnStock vào DB...")
    try:
        db_stocks = StockAllocation.query.all()
        if db_stocks:
            tickers_list = [stock.ticker.upper().strip() for stock in db_stocks]
            
            # Gọi API lấy bảng giá mới nhất
            live_prices = get_live_stock_prices(tickers_list)
            
            for stock in db_stocks:
                ticker_upper = stock.ticker.upper().strip()
                if ticker_upper in live_prices:
                    # Gán giá trị mới vào trường price (Float) của Model
                    stock.price = live_prices[ticker_upper]
                    
                    # Tự động tính toán lại dòng tiền hiện tại dựa trên giá mới (nếu đã có lượng tiền đầu tư trước đó)
                    if stock.amount > 0 and stock.price > 0:
                        raw_shares = stock.amount / stock.price
                        stock.shares = int(raw_shares // 100) * 100  # Lô tròn 100 sàn HOSE (Integer)
                        stock.amount = stock.shares * stock.price     # Cập nhật số tiền khớp thực tế (Float)

            db.session.commit()
            print("✅ [HOME] Đã cập nhật giá mới và ghi nhận thời gian updated_at.")
    except Exception as e:
        print(f"⚠️ [HOME] Lỗi đồng bộ dữ liệu: {e}")
        db.session.rollback()
    return render_template("home.html")


@app.route("/income", methods=["GET", "POST"])
def income():
    if request.method == "POST":
        description = (
            request.form.get("description") or ""
        ).strip()
        amount_str = (
            request.form.get("amount") or ""
        ).strip()
        category = (
            request.form.get("category") or ""
        ).strip()
        date_str = (
            request.form.get("date") or ""
        ).strip()
        if not description or not amount_str:
            flash("Please fill all fields", "error")
            return redirect(url_for("income"))
        try:
            amount = float(amount_str)
        except ValueError:
            flash("Invalid amount", "error")
            return redirect(url_for("income"))
        try:
            d = (
                datetime.strptime(
                    date_str,
                    "%Y-%m-%d"
                ).date()
                if date_str
                else date.today()
            )
        except ValueError:
            d = date.today()
        new_income = Income(
            description=description,
            amount=amount,
            category=category,
            date=d
        )
        db.session.add(new_income)
        db.session.commit()
        flash("Income added", "success")
        return redirect(url_for("income"))
    incomes = (
        Income.query
        .order_by(
            Income.date.desc(),
            Income.id.desc()
        )
        .all()
    )
    I_CATEGORIES = [
    "Sales Revenue",
    "Service Revenue",
    "Investment Income",
    "Loan received",
    "Capital Contribution",
    "Asset Sale",
    "Interest Income",
    "Other"
    ]
    # PIE CHART
    i_cat_q = db.session.query(
        Income.category,
        func.sum(Income.amount)
    )

    i_cat_rows = (
        i_cat_q
        .group_by(Income.category)
        .all()
    )
    i_cat_labels = [
        c for c, _ in i_cat_rows
    ]
    i_cat_values = [
        round(float(s or 0), 2)
        for _, s in i_cat_rows
    ]
    # MONTHLY BAR CHART

    i_month_q = db.session.query(
        extract('year', Income.date),
        extract('month', Income.date),
        func.sum(Income.amount)
    )

    i_month_rows = (
        i_month_q
        .group_by(
            extract('year', Income.date),
            extract('month', Income.date)
        )
        .order_by(
            extract('year', Income.date),
            extract('month', Income.date)
        )
        .all()
    )
    i_month_labels = [
        f"{int(y)}-{int(m):02d}"
        for y, m, _ in i_month_rows
    ]
    i_month_values = [
        round(float(s or 0), 2)
        for _, _, s in i_month_rows
    ]
    return render_template(
        "income.html",
        incomes=incomes,
        i_categories=I_CATEGORIES,
        today=date.today().isoformat(), 
        i_cat_labels=i_cat_labels,
        i_cat_values=i_cat_values,
        i_month_labels=i_month_labels,
        i_month_values=i_month_values
    )

@app.route("/delete_income/<int:id>", methods=["POST"])
def delete_income(id):

    income = Income.query.get_or_404(id)

    db.session.delete(income)

    db.session.commit()

    flash("Income deleted", "success")

    return redirect(url_for("income"))

@app.route("/expense", methods=["GET","POST"])
def expense():
    if request.method == "POST":
        description = (
            request.form.get("description") or ""
        ).strip()
        amount_str = (
            request.form.get("amount") or ""
        ).strip()
        category = (
            request.form.get("category") or ""
        ).strip()
        date_str = (
            request.form.get("date") or ""
        ).strip()
        if not description or not amount_str:
            flash("Please fill all fields", "error")
            return redirect(url_for("expense"))
        try:
            amount = float(amount_str)
        except ValueError:
            flash("Invalid amount", "error")
            return redirect(url_for("expense"))
        try:
            d = (
                datetime.strptime(
                    date_str,
                    "%Y-%m-%d"
                ).date()
                if date_str
                else date.today()
            )
        except ValueError:
            d = date.today()
        new_expense = Expense(
            description=description,
            amount=amount,
            category=category,
            date=d
        )
        db.session.add(new_expense)
        db.session.commit()
        flash("Expense added", "success")
        return redirect(url_for("expense"))
    expenses = (
        Expense.query
        .order_by(
            Expense.date.desc(),
            Expense.id.desc()
        )
        .all()
    )
    E_CATEGORIES = ["Inventory Purchase",
    "Salary",
    "Rent",
    "Utilities",
    "Marketing",
    "Tax",
    "Loan Repayment",
    "Equipment Purchase",
    "Software & Tools", 
    "Logistics",
    "Insurance",
    "Maintenance",
    "Other"]
    # PIE CHART
    e_cat_q = db.session.query(
        Expense.category,
        func.sum(Expense.amount)
    )

    e_cat_rows = (
        e_cat_q
        .group_by(Expense.category)
        .all()
    )
    e_cat_labels = [
        c for c, _ in e_cat_rows
    ]
    e_cat_values = [
        round(float(s or 0), 2)
        for _, s in e_cat_rows
    ]
    # MONTHLY BAR CHART

    e_month_q = db.session.query(
        extract('year', Expense.date),
        extract('month', Expense.date),
        func.sum(Expense.amount)
    )

    e_month_rows = (
        e_month_q
        .group_by(
            extract('year', Expense.date),
            extract('month', Expense.date)
        )
        .order_by(
            extract('year', Expense.date),
            extract('month', Expense.date)
        )
        .all()
    )
    e_month_labels = [
        f"{int(y)}-{int(m):02d}"
        for y, m, _ in e_month_rows
    ]
    e_month_values = [
        round(float(s or 0), 2)
        for _, _, s in e_month_rows
    ]
    return render_template(
        "expense.html",
        expenses=expenses,
        e_categories=E_CATEGORIES,
        today=date.today().isoformat(), 
        e_cat_labels=e_cat_labels,
        e_cat_values=e_cat_values,
        e_month_labels=e_month_labels,
        e_month_values=e_month_values
    )

@app.route("/delete_expense/<int:id>", methods=["POST"])
def delete_expense(id):
    expense = Expense.query.get_or_404(id)
    db.session.delete(expense)
    db.session.commit()
    flash("Expense deleted", "success")

    return redirect(url_for("expense"))

@app.route("/net")
def net():
    e_month_q = db.session.query(
        extract('year', Expense.date),
        extract('month', Expense.date),
        func.sum(Expense.amount)
    )
    e_month_rows = (
        e_month_q
        .group_by(
            extract('year', Expense.date),
            extract('month', Expense.date)
        )
        .order_by(
            extract('year', Expense.date),
            extract('month', Expense.date)
        )
        .all()
    )
    e_labels = [
        f"{int(y)}-{int(m):02d}"
        for y, m, _ in e_month_rows
    ]
    e_values = [
        round(float(s or 0), 2)
        for _, _, s in e_month_rows
    ]
    i_month_q = db.session.query(
        extract('year', Income.date),
        extract('month', Income.date),
        func.sum(Income.amount)
    )
    i_month_rows = (
        i_month_q
        .group_by(
            extract('year', Income.date),
            extract('month', Income.date)
        )
        .order_by(
            extract('year', Income.date),
            extract('month', Income.date)
        )
        .all()
    )
    i_labels = [
        f"{int(y)}-{int(m):02d}"
        for y, m, _ in i_month_rows
    ]
    i_values = [
        round(float(s or 0), 2)
        for _, _, s in i_month_rows
    ]
    net_labels = list(
        set(e_labels).union(set(i_labels))
    )
    net_labels.sort()
    net_values = []
    for l in net_labels:
        if l in e_labels:
            e = e_values[e_labels.index(l)]
        else:
            e = 0
        if l in i_labels:
            i = i_values[i_labels.index(l)]
        else:
            i = 0
        net_values.append(i - e)

    return render_template(
        "net.html",
        net_labels=net_labels,
        net_values=net_values
    )



@app.route("/investment", methods=["GET", "POST"])
def investment():
    db.session.expire_all()
    
    income_total = db.session.query(func.sum(Income.amount)).scalar() or 0
    expense_total = db.session.query(func.sum(Expense.amount)).scalar() or 0
    net_cash = max(income_total - expense_total, 0)

    db_assets = AssetAllocation.query.all()
    db_stocks = StockAllocation.query.all()

    
    stock_asset = AssetAllocation.query.filter_by(
    asset_key="stocks"
    ).first()

    stock_budget = (
    stock_asset.current_amount
    if stock_asset
    else 0
    )

    if request.method == "POST":
        try:
            selected_asset = request.form.get("asset")          # Kiểm tra nếu bấm submit danh mục lớn
            selected_stock = request.form.get("submit_stocks")    # Kiểm tra nếu bấm submit cổ phiếu con

            # --- TRƯỜNG HỢP 1: SUBMIT DANH MỤC LỚN ---
            if selected_asset is not None:
                stock_asset = AssetAllocation.query.filter_by(
                        asset_key="stocks"
                    ).first()
                stock_budget = stock_asset.current_amount if stock_asset else 0
                allocated_amount = 0.0
                macro_amounts = {}

                # Đọc amount từ form cho tất cả các tài sản (trừ cash)
                for asset in db_assets:
                    if asset.asset_key == 'cash':
                        continue
                    input_val = request.form.get(f"amount_{asset.asset_key}", "0").replace(",", "")
                    val = float(input_val) if input_val else 0.0
                    macro_amounts[asset.asset_key] = val
                    allocated_amount += val

                if allocated_amount > net_cash:

                    flash("Over budget!", "error")

                    return redirect(url_for("investment"))

                # Tự động tính quỹ CASH bằng phần tiền dư còn lại
                remaining_cash = max(net_cash - allocated_amount, 0)
                macro_amounts['cash'] = remaining_cash

                # Lưu vào bảng AssetAllocation và tính lại % dựa trên Net Cash
                for asset in db_assets:
                    asset.current_amount = round(macro_amounts.get(asset.asset_key, 0.0), 0)
                    asset.current_allocation = round((asset.current_amount / net_cash * 100.0), 2) if net_cash > 0 else 0.0
                
                db.session.commit()


            if selected_stock is not None:

                total_allocated = 0.0
                stock_amounts = {}
                
                for stock in db_stocks:

                    input_val = request.form.get(
                        f"stock_amount_{stock.ticker}",
                        "0"
                    ).replace(",", "")

                    target_amount = (
                        float(input_val)
                        if input_val
                        else 0.0
                    )

                    if target_amount > 0 and stock.price > 0:

                        raw_share = (
                            target_amount / stock.price
                        )

                        adjusted_share = (
                            int(raw_share // 100) * 100
                        )

                        adjusted_amount = (
                            adjusted_share * stock.price
                        )

                    else:

                        adjusted_share = 0
                        adjusted_amount = 0

                    stock_amounts[stock.ticker] = adjusted_amount
                    total_allocated += adjusted_amount
                if total_allocated > stock_budget:

                    flash("Over budget!", "error")

                    return redirect(url_for("investment"))

                for stock in db_stocks:
                    stock.amount = stock_amounts[stock.ticker]
                    stock.shares = stock.amount/stock.price 
                    stock.allocation = round(
                        (
                            stock.amount
                            / stock_budget
                        ) * 100,
                        2
                    ) if stock_budget > 0 else 0.0
                    db.session.commit()
                
                

                stock_available_cash = max(
                    stock_budget - total_allocated,
                    0
                )

                



            # --- TRƯỜNG HỢP 2: SUBMIT CỔ PHIẾU CON ---

    # Tính toán remaining_cash của tổng tài sản để hiển thị khối trên cùng """
        except Exception as e:
            db.session.rollback()
            flash(f"Lỗi: {str(e)}", "error")
    allocated_amount = sum(asset.current_amount for asset in db_assets if asset.asset_key != 'cash')
    remaining_cash = max(net_cash - allocated_amount, 0)
    total_allocated = sum(stock.amount for stock in db_stocks)
    stock_available_cash = max(stock_budget-total_allocated,0)

    return render_template(
        "investment.html",
        net_cash=net_cash,
        assets=db_assets,
        stocks=db_stocks,
        remaining_cash=remaining_cash,
        stock_available_cash=stock_available_cash
    )

@app.route("/simulation")
def simulation():
    return redirect(url_for('simulation_asset', asset_type='gold'))

# --- ROUTE 2: Xử lý gộp chung (Tài sản đơn lẻ HOẶC nhóm 5 mã Cổ phiếu) ---
@app.route("/simulation/<asset_type>", methods=["GET", "POST"])
def simulation_asset(asset_type):
    db.session.expire_all()
    if asset_type not in ["gold", "saving", "usd", "cash", "stocks"]:
        return redirect(url_for('simulation_index'))

    # Đọc dữ liệu menu bên trái
    db_assets = AssetAllocation.query.all()

    # Khởi tạo các biến chứa dữ liệu truyền sang Frontend
    is_stocks_route = (asset_type == "stocks")
    simulation_results = {}  # Cấu trúc: { "Tên_Tài_Sản/Ticker": [Danh_sách_30_năm] }
    milestones_results = {}  # Cấu trúc: { "Tên_Tài_Sản/Ticker": {10:..., 20:..., 30:...} }
    current_rates = {}       # Lưu trữ lãi suất đang dùng để hiển thị lên Form

    if is_stocks_route:
        # Lấy toàn bộ 5 mã cổ phiếu trong DB ra để tính toán song song
        db_stocks = StockAllocation.query.all()
        
        for stock in db_stocks:
            ticker = stock.ticker.upper()
            principal = stock.amount
            
            # Đọc lãi suất (Ưu tiên số người dùng nhập từ Form POST, nếu không thì lấy mặc định)
            rate = float(request.form.get(f"rate_{ticker}", DEFAULT_RATES.get(ticker, 12.0)))
            current_rates[ticker] = rate
            
            # Tính toán chuỗi 30 năm cho mã này
            ticker_sim = []
            rate_decimal = rate / 100.0
            for year in range(0, 31):
                fv = principal * ((1 + rate_decimal) ** year)
                interest_earned = fv-principal
                roi_percentage = (interest_earned/principal *100) if principal>0 else 0.0
                ticker_sim.append({"year": year, "wealth": round(fv, 0), "principal":round(principal,0),"interest": round(fv - principal, 0), "roi":round(roi_percentage,1)})
                
            simulation_results[ticker] = ticker_sim
            milestones_results[ticker] = {10: ticker_sim[10], 20: ticker_sim[20], 30: ticker_sim[30]}
    else:
        # Xử lý cho các tài sản đơn lẻ (Gold, Saving, USD, Cash) như cũ
        asset_data = AssetAllocation.query.filter_by(asset_key=asset_type).first()
        principal = asset_data.current_amount if asset_data else 0
        display_name = asset_data.asset_name if asset_data else asset_type.upper()
        
        rate = float(request.form.get("custom_rate", DEFAULT_RATES.get(asset_type, 0.0)))
        current_rates[asset_type] = rate
        
        asset_sim = []
        rate_decimal = rate / 100.0
        for year in range(0, 31):
            fv = principal * ((1 + rate_decimal) ** year)
            interest_earned = fv-principal
            roi_percentage = (interest_earned/principal *100) if principal>0 else 0.0
            asset_sim.append({"year": year, "wealth": round(fv, 0), "principal":round(principal,0),"interest": round(fv - principal, 0), "roi":round(roi_percentage,1)})
            
        simulation_results[display_name] = asset_sim
        milestones_results[display_name] = {10: asset_sim[10], 20: asset_sim[20], 30: asset_sim[30]}

    return render_template(
        "simulation.html",
        assets=db_assets,
        current_id=asset_type,
        is_stocks_route=is_stocks_route,
        current_rates=current_rates,
        simulation_results=simulation_results,
        milestones_results=milestones_results
    )




if __name__ == "__main__":
    app.run(debug=False)