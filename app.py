from flask import Flask, render_template, request, redirect, url_for, flash, session
import pyodbc
import uuid
import hashlib
from datetime import datetime
from functools import wraps
from decimal import Decimal

app = Flask(__name__, template_folder="templates")
app.secret_key = "ticket_sim_2026_secret_key_abc123"
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400
app.config["SESSION_PERMANENT"] = False


# ===================== 数据库连接 Windows身份验证 =====================
def get_db_connection():
    try:
        conn_str = (
            "DRIVER={ODBC Driver 17 for SQL Server};"
            "SERVER=localhost\\SQLEXPRESS01;"
            "DATABASE=TicketSimDB;"
            "Trusted_Connection=yes;"
            "TrustServerCertificate=yes;"
            "Connection Timeout=5;"
        )
        conn = pyodbc.connect(conn_str)
        conn.autocommit = True
        return conn
    except Exception as e:
        print("数据库连接失败：", str(e))
        return None


# MD5加密工具
def hash_password(password):
    return hashlib.md5(password.encode("utf-8")).hexdigest()


# 生成订单号
def generate_order_sn():
    return f"TK{uuid.uuid4().hex[:16].upper()}"


# ===================== 权限装饰器 =====================
# 未登录拦截（基础）
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session or session["user"] is None:
            flash("请先登录账号", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


# 仅普通用户可访问：购票、订单、改签、退票等前台业务
def user_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session or session["user"] is None:
            flash("请先登录账号", "warning")
            return redirect(url_for("login"))
        user_role = session["user"].get("role", "")
        if user_role != "user":
            flash("管理员账号禁止使用购票前台功能，请进入管理后台", "danger")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)

    return decorated


# 仅管理员可访问：所有/admin后台路由
def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session or session["user"] is None:
            flash("请先登录账号", "warning")
            return redirect(url_for("login"))
        user_role = session["user"].get("role", "")
        if user_role != "admin":
            flash("当前账号无管理员后台权限", "danger")
            return redirect(url_for("index"))
        return f(*args, **kwargs)

    return decorated


# ===================== 前台路由（仅普通用户可访问） =====================
@app.route('/')
@user_required
def index():
    user_info = session.get("user", None)
    # 新增：查询当前用户可改签的订单
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT o.order_sn, t.train_no, CONCAT(t.start_station,'→',t.end_station), o.pay_status, o.seat_type, o.real_pay
        FROM orders o
        LEFT JOIN train t ON o.train_id = t.train_id
        WHERE o.user_id = ? AND o.pay_status IN (1,2)
        ORDER BY o.create_time DESC
    """, (user_info["id"],))
    orders = cur.fetchall()
    conn.close()
    # 把订单列表传给首页模板
    return render_template("index.html", user=user_info, orders=orders)


# 用户登录（统一登录入口，区分管理员/普通用户）
@app.route('/login', methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")
    account = request.form.get("account", "").strip()
    pwd = request.form.get("password", "").strip()
    if not account or not pwd:
        flash("账号、密码不能为空", "warning")
        return redirect(url_for("login"))
    conn = get_db_connection()
    if not conn:
        flash("数据库连接失败，无法登录", "danger")
        return redirect(url_for("login"))
    cur = conn.cursor()
    cur.execute("SELECT id, account, password, name, role FROM [user] WHERE account = ?", (account,))
    row = cur.fetchone()
    conn.close()
    if not row:
        flash("该账号不存在", "danger")
        return redirect(url_for("login"))
    uid, acc, db_pwd, name, role = row
    if db_pwd == hash_password(pwd):
        session["user"] = {
            "id": uid,
            "account": acc,
            "name": name,
            "role": role
        }
        flash(f"欢迎您，{name}", "success")
        # 角色自动分发页面
        if role == "admin":
            return redirect(url_for("dashboard"))
        else:
            return redirect(url_for("index"))
    flash("密码输入错误", "danger")
    return redirect(url_for("login"))


# 用户注册（仅普通用户注册，注册默认role=user）
@app.route('/register', methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")
    account = request.form.get("account", "").strip()
    name = request.form.get("name", "").strip()
    pwd = request.form.get("password", "").strip()
    phone = request.form.get("phone", "").strip()
    if not account or not pwd:
        flash("账号与密码为必填项", "warning")
        return redirect(url_for("register"))
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM [user] WHERE account = ?", (account,))
    if cur.fetchone():
        conn.close()
        flash("该账号已被注册，请更换账号", "danger")
        return redirect(url_for("register"))
    md5_pwd = hash_password(pwd)
    cur.execute("INSERT INTO [user](account,password,name,phone,role) VALUES(?,?,?,?,?)",
                (account, md5_pwd, name, phone, "user"))
    conn.commit()
    conn.close()
    flash("注册成功，请前往登录", "success")
    return redirect(url_for("login"))


# 退出登录（全局通用）
@app.route('/logout')
def logout():
    session.clear()
    flash("已安全退出，请重新登录", "info")
    return redirect(url_for("login"))


# 操作指南页面（仅普通用户查看）
@app.route('/guide')
@user_required
def guide():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM guide ORDER BY create_time DESC")
    guide_list = cur.fetchall()
    conn.close()
    return render_template("guide.html", guide_list=guide_list)


# 交通资讯页面（仅普通用户查看）
@app.route('/news')
@user_required
def news():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM news ORDER BY create_time DESC")
    news_list = cur.fetchall()
    conn.close()
    return render_template("news.html", news_list=news_list)


# 车次查询购票
@app.route('/query_train', methods=["GET", "POST"])
@user_required
def query_train():
    train_list = []
    if request.method == "POST":
        start_station = request.form["start_station"].strip()
        end_station = request.form["end_station"].strip()
        travel_date = request.form["travel_date"].strip()
        train_type = request.form["train_type"].strip()
        conn = get_db_connection()
        if conn:
            cur = conn.cursor()
            sql = """
                SELECT train_id, train_no, train_type, start_station, end_station, start_time, end_time,
                duration, second_price, first_price, business_price, stock
                FROM train
                WHERE start_station = ? AND end_station = ? AND CONVERT(date, start_time) = ? AND status = 1
            """
            params = [start_station, end_station, travel_date]
            if train_type != "":
                sql += " AND train_type = ?"
                params.append(train_type)
            cur.execute(sql, params)
            train_list = cur.fetchall()
            conn.close()
    return render_template("query_train.html", trains=train_list)


# 选择座位页面
# 选择座位页面
@app.route('/passenger/<int:train_id>')
@user_required
def passenger(train_id):
    conn = get_db_connection()
    train_data = None
    s2 = 0
    s1 = 0
    sbus = 0
    if conn:
        cur = conn.cursor()
        # 查询时额外读取三类座位独立余票
        cur.execute("""
            SELECT train_no, start_station, end_station, start_time, end_time, duration,
                   second_price, first_price, business_price, stock, seat2_num, seat1_num, seat_bus_num
            FROM train WHERE train_id = ? AND status = 1
        """, (train_id,))
        train_data = cur.fetchone()
        if train_data:
            s2 = train_data[10]
            s1 = train_data[11]
            sbus = train_data[12]
        conn.close()
    if not train_data:
        flash("该车次不存在或已停运", "danger")
        return redirect(url_for("query_train"))
    # 把三类余票传给模板
    return render_template("passenger.html", train=train_data, train_id=train_id, s2=s2, s1=s1, sbus=sbus)

# 支付下单
# 支付下单（修复分座位库存扣减）
@app.route('/pay', methods=["POST"])
@user_required
def pay():
    train_id = int(request.form["train_id"])
    seat_type_code = request.form["seat_type"] # 2/1/bus
    price = float(request.form["price"])
    user_id = session["user"]["id"]
    order_sn = generate_order_sn()
    expire_time = datetime.fromtimestamp(datetime.now().timestamp() + 900)

    # 1、座位类型转为中文
    if seat_type_code == "2":
        db_seat_name = "二等座"
    elif seat_type_code == "1":
        db_seat_name = "一等座"
    elif seat_type_code == "bus":
        db_seat_name = "商务座"
    else:
        db_seat_name = seat_type_code

    conn = get_db_connection()
    cur = conn.cursor()
    # 读取车次库存
    cur.execute("SELECT stock,seat2_num,seat1_num,seat_bus_num FROM train WHERE train_id=?", (train_id,))
    row = cur.fetchone()
    total_stock = row[0]
    s2 = row[1]
    s1 = row[2]
    s_bus = row[3]

    # 校验对应座位余票并计算新库存
    if seat_type_code == "2":
        if s2 <= 0:
            flash("二等座无剩余车票，无法下单", "danger")
            conn.close()
            return redirect(url_for("query_train"))
        ns2 = s2 - 1
        ns1 = s1
        nsbus = s_bus
    elif seat_type_code == "1":
        if s1 <= 0:
            flash("一等座无剩余车票，无法下单", "danger")
            conn.close()
            return redirect(url_for("query_train"))
        ns1 = s1 - 1
        ns2 = s2
        nsbus = s_bus
    elif seat_type_code == "bus":
        if s_bus <= 0:
            flash("商务座无剩余车票，无法下单", "danger")
            conn.close()
        nsbus = s_bus - 1
        ns2 = s2
        ns1 = s1
    else:
        flash("座位类型参数错误", "danger")
        conn.close()
        return redirect(url_for("query_train"))
    new_total = total_stock - 1

    # ========== 自动分配车厢、座位号核心逻辑 ==========
    # 读取该座位类型固定车厢/单车厢座位数
    cur.execute("SELECT carriage_count, seat_per_car FROM seat_config WHERE seat_type=?", (db_seat_name,))
    cfg = cur.fetchone()
    car_total, per_car = cfg[0], cfg[1]
    # 查询当前该车次该类型已售出多少张，用来分配座位
    cur.execute("SELECT COUNT(*) FROM orders WHERE train_id=? AND seat_type=?", (train_id, db_seat_name))
    sold = cur.fetchone()[0]
    # 计算车厢号、座位号
    carriage = (sold // per_car) + 1
    seat_no = (sold % per_car) + 1
    # ==================================================

    # 插入订单，新增carriage、seat_no
    cur.execute("""
        INSERT INTO orders(
            order_sn, user_id, train_id, seat_type, carriage, seat_no, original_price, real_pay, pay_status, expire_time
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
    """, (order_sn, user_id, train_id, db_seat_name, carriage, seat_no, price, price, expire_time))

    # 更新车次库存
    cur.execute("""
        UPDATE train
        SET stock=?, seat2_num=?, seat1_num=?, seat_bus_num=?
        WHERE train_id = ?
    """, (new_total, ns2, ns1, nsbus, train_id))
    conn.commit()
    conn.close()
    return render_template("pay.html", order_sn=order_sn, price=price)

# 支付成功页面
@app.route('/pay_success/<order_sn>')
@user_required
def pay_success(order_sn):
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        cur.execute("UPDATE orders SET pay_status = 1 WHERE order_sn = ?", (order_sn,))
        conn.commit()
        conn.close()
    flash("购票支付成功！", "success")
    return redirect(url_for("my_order"))


#我的车票
@app.route('/my_ticket')
@user_required
def my_ticket():
    user_id = session["user"]["id"]
    conn = get_db_connection()
    ticket_list = []
    if conn:
        cur = conn.cursor()
        # 关联订单+车次，取出发车、到达、车厢座位、票价、座位类型等完整车票信息
        sql = """
            SELECT
                o.order_sn,
                t.train_no,
                CONCAT(t.start_station, '→', t.end_station) AS travel,
                t.start_time,
                t.end_time,
                o.seat_type,
                ISNULL(o.carriage, 0) AS carriage,
                ISNULL(o.seat_no, 0) AS seat_no,
                o.real_pay,
                o.pay_status,
                o.create_time
            FROM orders o
            LEFT JOIN train t ON o.train_id = t.train_id
            WHERE o.user_id = ?
            AND o.pay_status IN (1, 2) -- 只展示已支付/已改签有效车票，待支付、已退票不显示
            ORDER BY t.start_time ASC
        """
        cur.execute(sql, (user_id,))
        ticket_list = cur.fetchall()
        conn.close()
    return render_template("my_ticket.html", tickets=ticket_list)

# 我的订单（个人订单）
@app.route('/my_order')
@user_required
def my_order():
    user_id = session["user"]["id"]
    order_list = []
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        sql = """
        SELECT 
            o.order_sn, 
            t.train_id, -- 新增：数字车次主键，下标 o[1]
            u.account, 
            t.train_no, 
            CONCAT(t.start_station,'→',t.end_station), 
            o.seat_type, 
            o.pay_status, 
            o.create_time,
            o.carriage,
            o.seat_no,
            o.real_pay -- 票价，下标 o[10]
        FROM orders o 
        LEFT JOIN [user] u ON o.user_id = u.id 
        LEFT JOIN train t ON o.train_id = t.train_id
        WHERE o.user_id = ?
        ORDER BY o.create_time DESC
        """
        cur.execute(sql, (user_id,))
        order_list = cur.fetchall()
        conn.close()
    return render_template("my_order.html", orders=order_list)

# 退票接口
# 退票接口（端点名改为refund，适配前端url_for('refund')）
# 退票接口（修复转换报错+同步更新订单为已退票）
@app.route("/refund", methods=["POST"])
@user_required
def refund():
    # 捕获数字转换异常，避免页面500崩溃
    try:
        train_id_str = request.form.get("train_id", "")
        if not train_id_str.isdigit():
            flash("参数错误：车次ID必须为数字", "danger")
            return redirect(url_for("my_order"))
        train_id = int(train_id_str)
    except ValueError:
        flash("参数解析失败，请重试", "danger")
        return redirect(url_for("my_order"))

    seat_type = request.form.get("seat_type", "")
    order_sn = request.form.get("order_sn", "")
    conn = get_db_connection()
    cur = conn.cursor()
    # 查询车次库存
    cur.execute("SELECT stock,seat2_num,seat1_num,seat_bus_num FROM train WHERE train_id=?", (train_id,))
    row = cur.fetchone()
    if not row:
        flash("未查询到该车次，退票失败", "danger")
        conn.close()
        return redirect(url_for("my_order"))
    total = row[0]
    s2 = row[1]
    s1 = row[2]
    s_bus = row[3]

    new_s2 = s2
    new_s1 = s1
    new_sbus = s_bus
    if seat_type == "2":
        new_s2 = s2 + 1
    elif seat_type == "1":
        new_s1 = s1 + 1
    elif seat_type == "bus":
        new_sbus = s_bus + 1
    else:
        flash("座位类型错误", "danger")
        conn.close()
        return redirect(url_for("my_order"))

    new_total = total + 1
    # 更新车次库存
    cur.execute("""
        UPDATE train
        SET stock=?, seat2_num=?, seat1_num=?, seat_bus_num=?
        WHERE train_id=?
    """, (new_total, new_s2, new_s1, new_sbus, train_id))
    # 将订单状态改为已退票 3
    cur.execute("UPDATE orders SET pay_status=3 WHERE order_sn=?", (order_sn,))
    conn.commit()
    conn.close()
    flash("退票成功，车票已返还库存", "success")
    return redirect(url_for("my_order"))

# 改签选择车次页面
@app.route('/change_ticket')
@user_required
def change_ticket():
    order_sn = request.args.get("order_sn", "")
    if not order_sn:
        flash("订单参数错误", "danger")
        return redirect(url_for("my_order"))
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT t.start_station, t.end_station, t.train_no, o.seat_type, o.real_pay, o.pay_status
        FROM orders o
        LEFT JOIN train t ON o.train_id = t.train_id
        WHERE o.order_sn = ? AND o.user_id = ?
    """, (order_sn, session["user"]["id"]))
    order_info = cur.fetchone()
    if not order_info:
        conn.close()
        flash("该订单不可改签", "danger")
        return redirect(url_for("my_order"))
    orig_start, orig_end, orig_train, orig_seat, orig_price, pay_status = order_info

    if pay_status == 2:
        conn.close()
        # 跳转首页，提示在首页顶部展示
        flash("该订单仅可改签一次，无法再次办理改签", "danger")
        return redirect(url_for("index"))  # 跳转首页，不再留在my_order页面

    # 正常改签逻辑不变
    cur.execute("SELECT * FROM train WHERE start_station = ? AND end_station = ? AND status = 1",
                (orig_start, orig_end))
    train_list = cur.fetchall()
    conn.close()
    return render_template("change_ticket.html",
                           trains=train_list,
                           order_sn=order_sn,
                           orig_start=orig_start,
                           orig_end=orig_end,
                           orig_train=orig_train,
                           orig_seat=orig_seat,
                           orig_price=orig_price)


# 改签提交接口
@app.route('/do_change_ticket', methods=["POST"])
@user_required
def do_change_ticket():
    old_order_sn = request.form["order_sn"].strip()
    new_train_id = int(request.form["new_train_id"])
    new_seat_type = request.form["new_seat_type"].strip()
    user_id = session["user"]["id"]
    old_train_id = 0
    conn = get_db_connection()
    if not conn:
        flash("数据库连接失败", "danger")
        return redirect(url_for("my_order"))
    cur = conn.cursor()
    # 校验原订单，获取原车ID、原价
    cur.execute("SELECT user_id,pay_status,real_pay,train_id,seat_type FROM orders WHERE order_sn = ?", (old_order_sn,))
    row = cur.fetchone()
    if not row or row[0] != user_id or row[1] != 1:
        conn.close()
        flash("仅已支付订单可改签", "warning")
        return redirect(url_for("my_order"))
    old_price = float(row[2])
    old_train_id = row[3]
    old_seat_name = row[4]

    # 获取新车次各座位票价
    cur.execute("SELECT second_price, first_price, business_price FROM train WHERE train_id = ?", (new_train_id,))
    price_row = cur.fetchone()
    # 转换前端传入的座位标识为中文（和pay接口统一）
    if new_seat_type == "二等座":
        new_price = float(price_row[0])
        db_seat_name = "二等座"
    elif new_seat_type == "一等座":
        new_price = float(price_row[1])
        db_seat_name = "一等座"
    else:
        new_price = float(price_row[2])
        db_seat_name = "商务座"
    diff = new_price - old_price

    # ============ 新增：读取座位配置、自动分配车厢+座位号 ============
    # 读取该座位类型固定车厢、单车厢座位容量
    cur.execute("SELECT carriage_count, seat_per_car FROM seat_config WHERE seat_type=?", (db_seat_name,))
    cfg = cur.fetchone()
    car_total, per_car = cfg[0], cfg[1]
    # 查询新车次该座位类型已售出订单数量，用于计算座位编号
    cur.execute("SELECT COUNT(*) FROM orders WHERE train_id=? AND seat_type=?", (new_train_id, db_seat_name))
    sold_count = cur.fetchone()[0]
    # 计算车厢号、座位号
    new_carriage = (sold_count // per_car) + 1
    new_seat_no = (sold_count % per_car) + 1
    # ==================================================================

    # 差价>0 需要支付差价，跳转差价支付页面
    if diff > 0:
        conn.close()
        return render_template("pay_diff.html",
                               order_sn=old_order_sn,
                               new_train_id=new_train_id,
                               new_seat_type=new_seat_type,
                               old_train_id=old_train_id,
                               old_price=old_price,
                               new_price=new_price,
                               diff=diff)
    # 差价≤0：直接完成改签，自动退还差价
    cur.execute("""
        UPDATE orders 
        SET train_id=?, seat_type=?, real_pay=?, pay_status=?, carriage=?, seat_no=? 
        WHERE order_sn=?
    """, (new_train_id, db_seat_name, new_price, 2, new_carriage, new_seat_no, old_order_sn))
    # 改签库存：原车次+1，新车次-1
    cur.execute("UPDATE train SET stock = stock + 1 WHERE train_id = ?", (old_train_id,))
    cur.execute("UPDATE train SET stock = stock - 1 WHERE train_id = ?", (new_train_id,))
    # 同步扣减/增加对应座位独立库存
    # 1. 释放原车座位库存
    if old_seat_name == "二等座":
        cur.execute("UPDATE train SET seat2_num = seat2_num + 1 WHERE train_id = ?", (old_train_id,))
    elif old_seat_name == "一等座":
        cur.execute("UPDATE train SET seat1_num = seat1_num + 1 WHERE train_id = ?", (old_train_id,))
    elif old_seat_name == "商务座":
        cur.execute("UPDATE train SET seat_bus_num = seat_bus_num + 1 WHERE train_id = ?", (old_train_id,))
    # 2. 扣减新车座位库存
    if db_seat_name == "二等座":
        cur.execute("UPDATE train SET seat2_num = seat2_num - 1 WHERE train_id = ?", (new_train_id,))
    elif db_seat_name == "一等座":
        cur.execute("UPDATE train SET seat1_num = seat1_num - 1 WHERE train_id = ?", (new_train_id,))
    elif db_seat_name == "商务座":
        cur.execute("UPDATE train SET seat_bus_num = seat_bus_num - 1 WHERE train_id = ?", (new_train_id,))

    conn.commit()
    conn.close()
    if diff < 0:
        flash(f"改签完成，自动退还差价{abs(diff):.2f}元，1-3个工作日原路返还", "success")
    else:
        flash("改签完成，新旧票价相等，无需补差价", "success")
    return redirect(url_for("my_order"))

# 差价支付完成接口
@app.route('/pay_diff_success', methods=["POST"])
@user_required
def pay_diff_success():
    old_order_sn = request.form["order_sn"].strip()
    new_train_id = int(request.form["new_train_id"])
    new_seat_type = request.form["new_seat_type"].strip()
    old_train_id = int(request.form["old_train_id"])
    new_price = float(request.form["new_price"])
    conn = get_db_connection()
    cur = conn.cursor()
    # 读取原订单旧座位类型，用于释放库存
    cur.execute("SELECT seat_type FROM orders WHERE order_sn = ?", (old_order_sn,))
    old_seat_name = cur.fetchone()[0]
    # 转换座位中文名称
    if new_seat_type == "二等座":
        db_seat_name = "二等座"
    elif new_seat_type == "一等座":
        db_seat_name = "一等座"
    else:
        db_seat_name = "商务座"

    # ============ 分配车厢座位逻辑 ============
    cur.execute("SELECT carriage_count, seat_per_car FROM seat_config WHERE seat_type=?", (db_seat_name,))
    cfg = cur.fetchone()
    car_total, per_car = cfg[0], cfg[1]
    cur.execute("SELECT COUNT(*) FROM orders WHERE train_id=? AND seat_type=?", (new_train_id, db_seat_name))
    sold_count = cur.fetchone()[0]
    new_carriage = (sold_count // per_car) + 1
    new_seat_no = (sold_count % per_car) + 1
    # ===========================================

    # 更新订单信息、状态改为已改签，写入车厢座位
    cur.execute("""
        UPDATE orders 
        SET train_id=?, seat_type=?, real_pay=?, pay_status=2, carriage=?, seat_no=? 
        WHERE order_sn=?
    """, (new_train_id, db_seat_name, new_price, new_carriage, new_seat_no, old_order_sn))
    # 库存更新：原车次释放，新车次占用
    cur.execute("UPDATE train SET stock = stock + 1 WHERE train_id = ?", (old_train_id,))
    cur.execute("UPDATE train SET stock = stock - 1 WHERE train_id = ?", (new_train_id,))
    # 独立座位库存释放原车、扣减新车
    if old_seat_name == "二等座":
        cur.execute("UPDATE train SET seat2_num = seat2_num + 1 WHERE train_id = ?", (old_train_id,))
    elif old_seat_name == "一等座":
        cur.execute("UPDATE train SET seat1_num = seat1_num + 1 WHERE train_id = ?", (old_train_id,))
    elif old_seat_name == "商务座":
        cur.execute("UPDATE train SET seat_bus_num = seat_bus_num + 1 WHERE train_id = ?", (old_train_id,))

    if db_seat_name == "二等座":
        cur.execute("UPDATE train SET seat2_num = seat2_num - 1 WHERE train_id = ?", (new_train_id,))
    elif db_seat_name == "一等座":
        cur.execute("UPDATE train SET seat1_num = seat1_num - 1 WHERE train_id = ?", (new_train_id,))
    elif db_seat_name == "商务座":
        cur.execute("UPDATE train SET seat_bus_num = seat_bus_num - 1 WHERE train_id = ?", (new_train_id,))

    conn.commit()
    conn.close()
    flash("差价支付成功，改签已完成！", "success")
    return redirect(url_for("my_order"))

# ===================== 管理员后台路由（全部@admin_required） =====================
# 管理员数据看板（后台首页）
@app.route('/admin/dashboard')
@admin_required
def dashboard():
    user_info = session["user"]
    conn = get_db_connection()
    total_order = 0
    total_user = 0
    total_train = 0
    if conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM orders")
        total_order = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM [user]")
        total_user = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM train WHERE status = 1")
        total_train = cur.fetchone()[0]
        conn.close()
    # 新增 user=user_info 传给模板，页面即可读取 {{ user.name }}
    return render_template("admin/dashboard.html",
                           user=user_info,
                           total_order=total_order,
                           total_user=total_user,
                           total_train=total_train)


# 车次管理列表
@app.route('/admin/train_manage')
@admin_required
def train_manage():
    keyword = request.args.get("keyword", "").strip()
    conn = get_db_connection()
    cur = conn.cursor()
    sql = "SELECT * FROM train "
    params = []
    if keyword:
        sql += "WHERE train_no LIKE ? OR train_type LIKE ? OR start_station LIKE ? OR end_station LIKE ? OR status LIKE ? "
        like_val = f"%{keyword}%"
        params = [like_val, like_val, like_val, like_val, like_val]
    sql += "ORDER BY train_id"
    cur.execute(sql, params)
    train_list = cur.fetchall()
    conn.close()
    return render_template("admin/train_manage.html", trains=train_list, keyword=keyword)


# 新增车次
@app.route('/admin/add_train', methods=["POST"])
@admin_required
def add_train():
    # 放在函数最开头，获取表单数据区域
    start_time = request.form.get("start_time")
    end_time = request.form.get("end_time")
    conn = get_db_connection()
    # 读取座位余票
    seat2 = int(request.form.get("seat2_num", 0))
    seat1 = int(request.form.get("seat1_num", 0))
    seat_bus = int(request.form.get("seat_bus_num", 0))
    total_stock = seat2 + seat1 + seat_bus

    cur = conn.cursor()
    cur.execute("""
        INSERT INTO train(
            train_no,train_type,start_station,end_station,start_time,end_time,duration,
            second_price,first_price,business_price,stock,status,seat2_num,seat1_num,seat_bus_num
        )
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        request.form["train_no"],
        request.form["train_type"],
        request.form["start_station"],
        request.form["end_station"],
        request.form["start_time"],
        request.form["end_time"],
        request.form["duration"],
        float(request.form["second_price"]),
        float(request.form["first_price"]),
        float(request.form["business_price"]),
        total_stock,
        1,
        seat2,
        seat1,
        seat_bus
    ))
    conn.commit()
    conn.close()
    flash("车次新增成功", "success")
    return redirect(url_for("train_manage"))


# 修改车次运行状态
@app.route('/admin/train_status', methods=["POST"])
@admin_required
def train_status():
    train_id = int(request.form.get("train_id"))
    status_text = request.form.get("status")
    # 文字转数字入库
    if status_text == "运行中":
        new_status = 1
    elif status_text == "停止运行":
        new_status = 0
    else:
        flash("状态参数非法", "danger")
        return redirect(url_for("train_manage"))
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE train SET status=? WHERE train_id=?", (new_status, train_id))
    conn.commit()
    conn.close()
    flash("车次状态修改成功", "success")
    return redirect(url_for("train_manage"))


# 删除车次（存在订单拦截）
@app.route('/admin/del_train/<int:tid>')
@admin_required
def del_train(tid):
    conn = get_db_connection()
    cur = conn.cursor()
    # 查询该车次是否存在任意订单记录
    cur.execute("SELECT COUNT(*) FROM orders WHERE train_id=?", (tid,))
    order_count = cur.fetchone()[0]
    if order_count > 0:
        conn.close()
        flash("该车次存在订单记录，禁止删除！", "danger")
        return redirect(url_for("train_manage"))
    # 无订单才可删除
    cur.execute("DELETE FROM train WHERE train_id=?", (tid,))
    conn.commit()
    conn.close()
    flash("车次删除成功", "success")
    return redirect(url_for("train_manage"))


# 用户管理列表
@app.route('/admin/user_manage')
@admin_required
def user_manage():
    user_list = []
    keyword = request.args.get("keyword", "").strip()
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        sql = "SELECT id, account, name, phone, role FROM [user] "
        params = []
        if keyword:
            # 支持搜索：账号、姓名、手机号、权限
            sql += "WHERE account LIKE ? OR name LIKE ? OR phone LIKE ? OR role LIKE ? "
            like_val = f"%{keyword}%"
            params = [like_val, like_val, like_val, like_val]
        sql += "ORDER BY id"
        cur.execute(sql, params)
        user_list = cur.fetchall()
        conn.close()
    return render_template("admin/user_manage.html", users=user_list, keyword=keyword)


# 后台新增用户
@app.route('/admin/add_user', methods=["POST"])
@admin_required
def add_user():
    account = request.form["account"].strip()
    name = request.form["name"].strip()
    pwd = request.form["password"].strip()
    phone = request.form["phone"].strip()
    role = request.form["role"]
    md5_pwd = hash_password(pwd)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM [user] WHERE account = ?", (account,))
    if cur.fetchone():
        conn.close()
        flash("账号已存在，无法重复创建", "danger")
        return redirect(url_for("user_manage"))
    cur.execute("INSERT INTO [user](account,password,name,phone,role) VALUES(?,?,?,?,?)",
                (account, md5_pwd, name, phone, role))
    conn.commit()
    conn.close()
    flash("用户创建成功", "success")
    return redirect(url_for("user_manage"))


# 删除用户
@app.route('/admin/del_user/<int:uid>')
@admin_required
def del_user(uid):
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM [user] WHERE id = ?", (uid,))
        conn.commit()
        conn.close()
    flash("用户删除成功", "success")
    return redirect(url_for("user_manage"))


# 全局订单管理
@app.route('/admin/order_manage')
@admin_required
def order_manage():
    order_list = []
    # 获取搜索关键词
    keyword = request.args.get("keyword", "").strip()
    conn = get_db_connection()
    if conn:
        cur = conn.cursor()
        # 基础SQL
        sql = """
            SELECT 
                o.order_sn, 
                u.account, 
                t.train_no, 
                CONCAT(t.start_station,'→',t.end_station), 
                o.seat_type, 
                o.real_pay, 
                o.pay_status, 
                o.create_time
            FROM orders o 
            LEFT JOIN [user] u ON o.user_id = u.id 
            LEFT JOIN train t ON o.train_id = t.train_id
        """
        params = []
        # 有搜索关键词时追加WHERE模糊匹配
        if keyword:
            sql += """
                WHERE o.order_sn LIKE ? OR u.account LIKE ? OR t.train_no LIKE ?
            """
            like_key = f"%{keyword}%"
            params = [like_key, like_key, like_key]
        # 排序
        sql += " ORDER BY o.create_time DESC"
        cur.execute(sql, params)
        order_list = cur.fetchall()
        conn.close()
    # 把关键词传给模板，回填输入框
    return render_template("admin/order_manage.html", orders=order_list, keyword=keyword)


# ===================== 发布交通资讯 =====================
@app.route('/admin/add_news', methods=["GET", "POST"])
@admin_required
def add_news():
    conn = get_db_connection()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        if not title or not content:
            flash("标题和内容不能为空", "danger")
            return redirect(url_for("add_news"))
        cur = conn.cursor()
        cur.execute("INSERT INTO news(title,content) VALUES(?,?)", (title, content))
        conn.commit()
        conn.close()
        flash("资讯发布成功", "success")
        return redirect(url_for("add_news"))
    conn.close()
    return render_template("admin/add_news.html")


# ===================== 发布操作指南 =====================
@app.route('/admin/add_guide', methods=["GET", "POST"])
@admin_required
def add_guide():
    conn = get_db_connection()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        if not title or not content:
            flash("标题和内容不能为空", "danger")
            return redirect(url_for("add_guide"))
        cur = conn.cursor()
        cur.execute("INSERT INTO guide(title,content) VALUES(?,?)", (title, content))
        conn.commit()
        conn.close()
        flash("指南发布成功", "success")
        return redirect(url_for("add_guide"))
    conn.close()
    return render_template("admin/add_guide.html")


# 程序启动入口
if __name__ == '__main__':
    print("自助购票系统")
    print("普通用户账号：user  密码：123456")
    print("管理员账号：admin 密码：123456")
    print("访问地址：http://127.0.0.1:5000")
    app.run(debug=True, host="127.0.0.1", port=5000)
