// 10分钟刷新一次
const REFRESH_INTERVAL = 600;
let countdown = REFRESH_INTERVAL;
let timer = null;

document.addEventListener('DOMContentLoaded', () => {
    loadGridStrategies();
    // Start countdown timer
    setInterval(() => {
        countdown--;
        if (countdown <= 0) {
            loadGridStrategies();
            countdown = REFRESH_INTERVAL;
        }
        updateTimerDisplay();
    }, 1000);
});

function updateTimerDisplay() {
    const el = document.getElementById('refresh-timer');
    if (el) {
        const m = Math.floor(countdown / 60);
        const s = countdown % 60;
        el.textContent = `更新倒计时: ${m}分${s}秒`;
    }
}

async function loadGridStrategies() {
    try {
        const res = await fetch('/api/signals');
        const data = await res.json();
        if (data.ok) {
            renderGridCards(data.strategies || []);
        } else {
            console.error('Failed to load strategies');
        }
    } catch (e) {
        console.error(e);
    }
}

function fmtNum(v) {
    const n = Number(v);
    if (isNaN(n)) return '-';
    return n.toFixed(2);
}

function fmtPct(v) {
    const n = Number(v);
    if (isNaN(n)) return '-';
    return n.toFixed(2) + '%';
}

function pctClass(v) {
    const n = Number(v);
    if (isNaN(n)) return '';
    if (n > 0) return 'chg-up';
    if (n < 0) return 'chg-down';
    return '';
}

function renderGridCards(strategies) {
    const container = document.getElementById('grid-cards');
    if (!container) return;

    container.innerHTML = '';

    if (strategies.length === 0) {
        container.innerHTML = '<div style="grid-column:1/-1;text-align:center;padding:40px;color:#999">暂无持仓策略数据</div>';
        return;
    }

    strategies.forEach(s => {
        const card = document.createElement('div');
        // Use inline styles to ensure 'Card' look within the grid
        card.style.background = '#f0fdf4';
        card.style.borderRadius = '12px';
        card.style.boxShadow = '0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06)';
        card.style.border = '1px solid #bbf7d0'; // Explicit visible border
        card.style.overflow = 'hidden';
        card.style.display = 'flex';
        card.style.flexDirection = 'column';

        const priceStyle = pctClass(s.change_pct) === 'chg-up' ? 'color:#ef4444' : (pctClass(s.change_pct) === 'chg-down' ? 'color:#10b981' : '');

        card.innerHTML = `
           <div class="head" style="background:transparent; padding:12px 16px; border-bottom:1px solid #dcfce7; display:flex; justify-content:space-between; align-items:center;">
              <div>
                  <b style="font-size:16px;">${s.name}</b> <span style="font-size:12px;color:#64748b;margin-left:4px;">${s.code}</span>
              </div>
              <div class="num ${pctClass(s.change_pct)}" style="font-weight:bold; font-size:14px;">${fmtPct(s.change_pct)}</div>
           </div>
           <div class="body" style="padding:16px; font-size:14px; color:#334155;">
              <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
                 <span style="color:#64748b">网格上沿</span> <span class="num">${fmtNum(s.upper)}</span>
              </div>
              <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
                 <span style="color:#64748b">网格下沿</span> <span class="num">${fmtNum(s.lower)}</span>
              </div>
              <div style="display:flex; justify-content:space-between; margin-bottom:12px; padding-bottom:10px; border-bottom:1px dashed #dcfce7;">
                 <span style="color:#64748b">步长</span> <span class="num">${fmtNum(s.step)}</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                 <span style="color:#475569">当前价格</span> <b class="num" style="font-size:16px; ${priceStyle}">${fmtNum(s.current_price)}</b>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center; background:rgba(22, 163, 74, 0.1); padding:8px; border-radius:6px; margin-top:5px;">
                 <span style="color:#15803d; font-weight:500;">建议买入</span> <b class="num" style="font-size:16px; color:#15803d;">${fmtNum(s.next_buy)}</b>
              </div>
           </div>
        `;
        container.appendChild(card);
    });
}

// 加载网格配置
async function loadGridConfigs() {
    try {
        const response = await fetch('/api/grid/configs');
        const result = await response.json();

        if (result.success) {
            gridConfigs = result.data;
            renderGridTable();
        } else {
            showError('加载配置失败');
        }
    } catch (error) {
        console.error('加载配置出错:', error);
        showError('网络错误');
    }
}

// 渲染表格
function renderGridTable() {
    const tbody = document.getElementById('gridTableBody');
    tbody.innerHTML = '';

    if (gridConfigs.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="10" style="text-align: center; color: var(--muted); padding: 30px;">
                    暂无持仓股票，请先在"持仓管理"页面添加持仓
                </td>
            </tr>
        `;
        return;
    }

    gridConfigs.forEach(config => {
        const row = createTableRow(config);
        tbody.appendChild(row);
    });
}

// 创建表格行
function createTableRow(config) {
    const row = document.createElement('tr');

    // 根据提醒状态设置行样式
    if (config.alert_status === 'buy') {
        row.classList.add('alert-buy');
    } else if (config.alert_status === 'sell') {
        row.classList.add('alert-sell');
    }

    // 区分自定义配置和自动配置
    let configBadge = '';
    if (config.is_custom) {
        configBadge = '<span class="pill" style="font-size: 11px; background: rgba(37, 99, 235, 0.1); border-color: rgba(37, 99, 235, 0.3);">自定义</span>';
    } else {
        const method = config.method === 'auto' ? '智能' : '简单';
        const volType = config.vol_type || '';
        configBadge = `<span class="pill" style="font-size: 11px; opacity: 0.7;">${method}${volType ? ' · ' + volType : ''}</span>`;
    }

    row.innerHTML = `
        <td>${config.code}<br/>${configBadge}</td>
        <td>${config.name}</td>
        <td class="num">${config.current_price.toFixed(2)}</td>
        <td class="num">${config.upper.toFixed(2)}</td>
        <td class="num">${config.lower.toFixed(2)}</td>
        <td class="num">
            ${config.step.toFixed(2)}
            <span style="font-size: 11px; color: var(--muted); margin-left: 2px;">
                (${config.current_price > 0 ? (config.step / config.current_price * 100).toFixed(2) : '0.00'}%)
            </span>
        </td>
        <td class="num">${config.next_buy_price.toFixed(2)}</td>
        <td class="num">${config.next_sell_price.toFixed(2)}</td>
        <td>${getAlertStatusHTML(config.alert_status)}</td>
        <td>
            <button class="act sm ghost" onclick="editConfig('${config.code}')">编辑</button>
            ${config.is_custom ? `<button class="act sm ghost" onclick="deleteConfig('${config.code}')">删除</button>` : ''}
        </td>
    `;

    return row;
}

// 获取提醒状态HTML
function getAlertStatusHTML(status) {
    const statusMap = {
        'buy': '<span class="pill buy">🟢 买入提醒</span>',
        'sell': '<span class="pill sell">🔴 卖出提醒</span>',
        'none': '<span class="pill">⚪ 无提醒</span>'
    };
    return statusMap[status] || '<span class="pill">未知</span>';
}

// 自动计算表单提交处理
function setupAutoCalcFormHandler() {
    const form = document.getElementById('autoCalcForm');
    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const code = document.getElementById('autoStockCode').value.trim();

        if (!code) {
            showError('请输入股票代码');
            return;
        }

        try {
            showSuccess('正在自动计算参数，请稍候...');

            const response = await fetch('/api/grid/auto-calculate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: code })
            });

            const result = await response.json();

            if (result.success) {
                const data = result.data;
                const volType = data.vol_type || '未知';
                const method = data.method === 'auto' ? '智能计算' : '简单策略';
                showSuccess(
                    `参数已自动计算并保存！\n` +
                    `方法：${method}\n` +
                    `波动类型：${volType}\n` +
                    `上沿：${data.upper} 下沿：${data.lower} 步长：${data.step}`
                );
                form.reset();
                await loadGridConfigs();
            } else {
                showError(result.message || '自动计算失败');
            }
        } catch (error) {
            console.error('自动计算出错:', error);
            showError('网络错误');
        }
    });
}

// 手动输入表单提交处理
function setupManualFormHandler() {
    const form = document.getElementById('manualConfigForm');
    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const data = {
            code: document.getElementById('manualStockCode').value.trim(),
            upper: parseFloat(document.getElementById('upperBound').value),
            lower: parseFloat(document.getElementById('lowerBound').value),
            step: parseFloat(document.getElementById('stepSize').value)
        };

        // 前端验证
        if (!data.code) {
            showError('请输入股票代码');
            return;
        }
        if (isNaN(data.upper) || isNaN(data.lower) || isNaN(data.step)) {
            showError('请输入有效的数字');
            return;
        }
        if (data.upper <= data.lower) {
            showError('网格上沿必须大于下沿');
            return;
        }
        if (data.step <= 0) {
            showError('网格步长必须大于0');
            return;
        }
        if (data.lower <= 0) {
            showError('网格下沿必须大于0');
            return;
        }

        try {
            const response = await fetch('/api/grid/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data)
            });

            const result = await response.json();

            if (result.success) {
                showSuccess('配置已保存');
                form.reset();
                await loadGridConfigs();
            } else {
                showError(result.message || '保存失败');
            }
        } catch (error) {
            console.error('保存配置出错:', error);
            showError('网络错误');
        }
    });
}

// 删除配置
async function deleteConfig(code) {
    if (!confirm(`确定要删除股票 ${code} 的自定义网格配置吗？\n删除后将使用自动计算的默认配置。`)) {
        return;
    }

    try {
        const response = await fetch(`/api/grid/config/${code}`, {
            method: 'DELETE'
        });

        const result = await response.json();

        if (result.success) {
            showSuccess('已恢复为自动计算配置');
            await loadGridConfigs();
        } else {
            showError(result.message || '删除失败');
        }
    } catch (error) {
        console.error('删除配置出错:', error);
        showError('网络错误');
    }
}

// 编辑配置（填充手动表单）
function editConfig(code) {
    const config = gridConfigs.find(c => c.code === code);
    if (!config) return;

    document.getElementById('manualStockCode').value = config.code;
    document.getElementById('upperBound').value = config.upper;
    document.getElementById('lowerBound').value = config.lower;
    document.getElementById('stepSize').value = config.step;

    // 滚动到手动表单位置
    document.getElementById('manualConfigForm').scrollIntoView({ behavior: 'smooth' });
}

// 清空手动表单
function clearManualForm() {
    document.getElementById('manualConfigForm').reset();
}

// 提示消息
function showSuccess(message) {
    alert('✓ ' + message);
}

function showError(message) {
    alert('✗ ' + message);
}

// 页面刷新函数（供base.html的手动同步按钮调用）
async function refreshPageData() {
    await loadGridConfigs();
}
