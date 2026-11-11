# 饭点 · 校园外卖点餐与配送系统

这是单机桌面原型。程序使用 Python 3.9 及以上版本的标准库，界面由 Tkinter 提供，数据通过 `sqlite3` 保存在本地文件中。

## 运行

在此目录打开终端，执行：

```powershell
python -B run.py
```

首次启动会初始化 `data/meal.sqlite3`，写入演示账号、两家店铺、六种菜品和预设地址。再次启动会读取已有数据。可以用 `--database data/another.sqlite3` 启动一份独立的演示数据。

## 演示一笔订单

1. 选择顾客 **林同学**，进入禾香小馆。加入照烧鸡腿饭和冰柠檬茶各一份，在购物车核对合计 **27 元**，提交订单并模拟支付成功。
2. 从「我的」切换到 **禾香店长**。在订单页接单、标记出餐，人工派给 **许配送员**。
3. 切换到 **许配送员**。接受任务、确认取餐，填写送达说明并确认送达。
4. 切回 **林同学**，在订单页确认收货。管理员可查看同一订单的状态、操作日志与经营统计。
5. 再提交并支付一笔订单，用商家账号拒单并填写原因。在顾客订单详情查看退款记录，在商家菜品页核对库存。

## 测试

```powershell
python -B -m unittest discover -s tests -v
```

测试使用独立的临时数据库。业务测试覆盖权限、组合筛选、订单与地址快照、重复提交、库存预占、退款、配送改派、手动超时、统计、持久化和事务回滚。桌面测试使用实际 Tk 控件切换角色，验证正常履约与拒单退款。

## 整体结构

```mermaid
flowchart TD
    Entry["run.py · 程序入口"] --> App["app.py · 启动与角色切换"]
    App --> Customer["customer_ui.py · 顾客界面"]
    App --> Staff["staff_ui.py · 三类管理工作台"]
    Customer --> Catalog["catalog.py · 账号、商品与购物车"]
    Customer --> Orders["orders.py · 订单、配送与退款"]
    Customer --> Queries["queries.py · 查询、统计与日志"]
    Staff --> Catalog
    Staff --> Orders
    Staff --> Queries
    Catalog --> DB["db.py · 连接与事务"]
    Orders --> DB
    Queries --> DB
    Schema["schema.sql · 表、约束与索引"] --> DB
    DB --> SQLite[("SQLite 数据文件")]
```

启动时，`run.py` 将数据库路径交给 `app.run()`。应用先用 `Database.initialize()` 建表并在空库写入演示数据，再打开账号选择窗口。选定账号后，`MealApplication.enter_account()` 根据角色加载对应界面。各界面共用 `presentation.py` 的中文状态与金额格式。

以「提交订单」为例，`CustomerView._submit_order()` 将店铺、地址、请求令牌和确认过的价格交给 `OrderService.create_order()`。服务通过 `Database.transaction()` 获取 SQLite 连接，用写在 Python 中的 SQL 校验购物车并保存订单和明细，同时预占库存、清除已结算的购物车项、写入日志。任一步骤失败都会回滚。成功后，顾客端通过 `QueryService.list_orders()` 刷新订单列表。

## Python 文件与关键函数

### [run.py](run.py)

命令行入口。`main()` 解析可选的 `--database` 参数，默认使用 `data/meal.sqlite3`，然后调用 `meal_app.app.run()`。

### [meal_app/__init__.py](meal_app/__init__.py)

标记 `meal_app` 为 Python 包，并提供包说明。该文件只包含文档字符串。

### [meal_app/app.py](meal_app/app.py)

负责应用启动、主窗口、账号选择与角色界面切换。

- `run()` 创建 Tk 主窗口，初始化数据库和样式，再启动 Tk 的事件循环。
- `configure_style()` 配置按钮、表格、标题与默认字体。
- `MealApplication.show_accounts()` 显示启用的演示账号，绑定进入按钮和键盘操作。
- `MealApplication.enter_account()` 调用账号服务核验并登记登录，按角色创建 `CustomerView` 或 `StaffView`，设置相应的窗口尺寸。

### [meal_app/customer_ui.py](meal_app/customer_ui.py)

实现手机样式的顾客五页、底部导航和滚动区域。

- `CustomerView.show()` 重新加载当前账号的购物车，调用相应页面的渲染方法，并刷新底部导航。`_run()` 执行界面操作，显示业务错误，并保留滚动位置刷新当前页。
- `_render_home()` 和 `_render_store()` 显示店铺搜索、筛选、菜单和选餐入口。`_change_quantity()` 通过商品服务修改购物车数量。
- `_render_cart()` 显示单店结算内容。`_checkout_summary()` 计算餐品、打包和配送费用，提示阻止结算的原因。`_submit_order()` 处理价格变动确认并调用下单服务。
- `_render_orders()` 和 `_order_detail()` 展示订单列表与详情。`_pay_dialog()` 提交模拟付款结果，页面也提供取消、问题上报和确认收货。
- `_render_account()` 展示个人信息、预设地址和切换账号入口。`_choose_address()` 提供可用地址选择。

### [meal_app/staff_ui.py](meal_app/staff_ui.py)

实现商家、配送员和管理员的工作台，通过标签页组织订单、配送、店铺与菜品、账号、统计和日志。

- `StaffView.perform()` 执行业务回调并显示业务错误。`StaffView.refresh()` 重新加载当前标签页，`StaffView.check_timeouts()` 供管理员手动执行超时检查。
- `OrderPanel.reload()` 按筛选条件加载订单。`OrderPanel.show_actions()` 根据订单状态和当前角色展示接拒单、出餐、派单或异常处理按钮。`OrderPanel.choose_courier()` 打开派单或改派表单。
- `TaskPanel.reload()` 加载可见的配送任务。`TaskPanel.show_details()` 展示配送信息并提供接受、拒绝、取餐、送达和问题上报操作。
- `MerchantPanel.edit_store()` 和 `MerchantPanel.edit_dish()` 打开店铺和菜品编辑表单。`AdminPanel.toggle_account()` 和 `AdminPanel.toggle_store()` 处理账号启停、强制停业与解除停业。
- `StatisticsPanel.reload()` 和 `LogPanel.reload()` 按筛选条件加载经营统计和操作日志。
- `RecordTable.replace()` 更新通用表格的数据，尽量保留原选中项。`FieldDialog.validate()` 提交表单，遇到业务校验错误时保留窗口供用户修改。

### [meal_app/presentation.py](meal_app/presentation.py)

提供界面共用的中文角色和状态映射，以及金额格式转换。

- `money()` 将整数分格式化为带人民币符号的显示金额。
- `cents_from_text()` 将用户输入的元金额校验并转换为整数分。
- `store_status()` 返回店铺的中文营业状态，强制停业优先显示。

### [meal_app/catalog.py](meal_app/catalog.py)

`CatalogService` 负责账号、预设地址、店铺、菜品和购物车。

- `list_accounts()` 提供演示账号列表。`login()` 校验账号并写入登录日志。`set_account_enabled()` 供管理员启停账号。
- `list_addresses()` 返回预设地址和可用性说明。`select_address()` 校验地址并保存当前顾客的选择。
- `list_stores()` 按关键词、分类和价格筛选店铺，组合条件须由同一款可售菜品满足。`list_dishes()` 按角色和分类返回可见菜品。
- `update_store()` 保存商家的店铺资料和营业状态。`set_forced_closed()` 供管理员强制停业或解除停业。
- `save_dish()` 新增或编辑菜品，校验价格、名称和库存。`delete_dish()` 对允许删除的菜品标记删除并下架，保留订单明细的关联。
- `get_cart()` 返回当前顾客的购物车及报价、库存和店铺费用。`set_cart_quantity()` 调整菜品数量，数量为零时移除。`clear_cart()` 清空指定店铺或整个购物车。

### [meal_app/orders.py](meal_app/orders.py)

`OrderService` 处理下单、库存、模拟支付、接拒单、配送、取消退款和超时。每项业务操作在事务内更新相关记录。

- `create_order()` 校验店铺、地址、价格和可售库存，保存订单快照并预占库存。同一顾客用同一请求令牌重试时返回已有订单。
- `pay()` 在模拟支付成功后扣除实物库存、释放预占并转为待接单。模拟失败时保留待支付状态。
- `accept_order()` 将本店订单转入制作中。`reject_order()` 对可拒的待接单订单执行全额模拟退款。`mark_ready()` 记录出餐时间。
- `assign()` 派发配送任务。`accept_delivery()`、`reject_delivery()`、`pick_up()` 和 `deliver()` 处理配送员操作。`complete()` 由顾客确认收货。
- `cancel()` 根据订单状态直接取消、退款或提交取消申请。`decide_cancel()` 供商家审批制作中的订单取消申请。
- `report_issue()` 记录顾客或配送员上报的问题。`resolve_issue()` 供管理员记录延迟、改派或退款。`refund_closed_store_order()` 供管理员逐笔处理强制停业店铺的待接单订单。
- `check_timeouts()` 由管理员手动触发。待支付满 15 分钟时取消，待接单满 5 分钟时退款，已送达满 24 小时时确认完成。
- `_transition()` 校验合法的状态转换并记录时间和日志。`_adjust_stock()` 维护实物库存和预占量。`_refund()` 创建退款记录、补回库存、关闭关联配送任务并更新订单状态。

### [meal_app/queries.py](meal_app/queries.py)

`QueryService` 为各角色提供只读的订单、配送、经营统计和日志查询。

- `list_orders()` 按角色和数据归属限制订单范围，支持状态、日期、店铺和订单号等筛选。`get_order()` 查询单笔订单及菜品、配送、退款详情。
- `list_deliveries()` 返回当前角色可以查看的配送记录。
- `statistics()` 按下单日期汇总完成量、营业额、客单价、退款额和热销菜品。营业额统计已完成订单，退款额单独汇总。
- `list_logs()` 查询权限范围内的操作日志，并对返回内容中的联系方式脱敏。`_scope_for_orders()` 为订单相关查询生成顾客、商家或配送员的归属条件。

### [meal_app/db.py](meal_app/db.py)

集中管理 SQLite 连接、事务、演示数据和业务服务共用的校验逻辑。

- `Database.initialize()` 读取并执行 [schema.sql](meal_app/schema.sql)。该 SQL 文件定义表、外键、唯一约束和索引。`_seed_demo()` 在空库写入演示账号、店铺、菜单和地址。
- `Database._connect()` 打开本地 SQLite 文件并启用外键检查。`Database.read()` 提供只读事务。`Database.transaction()` 提供写入事务，正常退出时提交，异常时回滚。
- `require_actor()` 检查账号是否存在、启用且属于允许的角色。`address_problem()` 检查地址的启用状态、配送距离和联系电话。
- `write_audit()` 使用调用方的数据库连接记录操作者、动作、对象和状态变化，使日志与相关业务变更一起提交。`mask_phone()` 和 `mask_contacts()` 用于隐藏联系方式。

### [tests/test_catalog_queries.py](tests/test_catalog_queries.py)

验证商品服务和查询服务。`setUp()` 为每个用例创建独立的临时数据库，`add_order()` 准备不同状态和日期的统计样本。`test_combined_filters_match_same_available_dish()` 检查组合筛选，`test_statistics_filter_by_created_date_and_scope()` 检查日期、统计口径和权限范围。

### [tests/test_orders.py](tests/test_orders.py)

验证订单和库存规则。`create_order()` 准备 27 元测试订单，`prepare_order()` 和 `deliver_order()` 推进订单状态。`test_27_yuan_order_can_be_submitted_once_and_fulfilled()` 检查重复提交和履约，`test_manual_timeouts_process_unpaid_unaccepted_and_delivered_orders()` 检查三类超时，`test_audit_failure_rolls_back_checkout_and_preserves_cart()` 检查写日志失败后的回滚。

### [tests/test_desktop.py](tests/test_desktop.py)

使用实际 Tk 控件和临时数据库验证角色操作。`click()` 按文字找到并触发按钮，`order_and_pay()` 通过界面下单并模拟付款。`test_checkout_delivery_refund_and_role_navigation()` 验证跨角色履约、拒单退款和顾客账号数据隔离。
