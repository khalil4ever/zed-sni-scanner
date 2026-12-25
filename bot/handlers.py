import asyncio
import time
import re
from collections import defaultdict

from aiogram import Router, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery

from bot.keyboards import main_menu, network_selection_keyboard, create_type_keyboard, create_country_keyboard
import os
from database.database import add_pool, daily_mark, daily_used, take_pool, pool_status
from scanner.tester import test_hostname, scan_multiport
from database.database import (
    save_result,
    get_hostname_stats,
    get_top_hostnames,
    add_monitored_host,
    remove_monitored_host,
    get_monitored_hosts,
    share_community_host,
    get_top_community_hosts,
)

router = Router()

RATE_LIMIT = 5
RATE_WINDOW = 60
user_tests = defaultdict(list)
user_custom_scan = {}
pending_sni = {}
create_daily = {}

NETWORK_HOSTNAMES = {
    "mtn": ["mtnid.mtn.zm", "imbankgroup.com", "m.drct.me"],
    "airtel": ["google.com", "airtel.co.zm"],
    "zamtel": ["apps.zamtel.co.zm", "prod.zamtelkwacha.co.zm", "pprod.zamtelkwacha.co.zm"],
}

def rate_limit_ok(user_id: int) -> bool:
    now = time.time()
    user_tests[user_id] = [t for t in user_tests[user_id] if now - t < RATE_WINDOW]
    if len(user_tests[user_id]) >= RATE_LIMIT:
        return False
    user_tests[user_id].append(now)
    return True

async def delete_later(message: Message, delay: int = 20):
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception:
        pass

@router.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "🇿🇲 <b>Zed SNI Scanner</b>\n\n"
        "Real hostname connectivity diagnostics.\n\n"
        "🧪 <b>Commands:</b>\n"
        "/test google.com\n"
        "/monitor google.com\n"
        "/monitored\n"
        "/unmonitor google.com\n"
        "/scan\n"
        "/stats google.com\n"
        "/share zamtel apps.zamtel.co.zm\n"
        "/top_zm\n\n"
        "Choose an option below:",
        reply_markup=main_menu(),
        parse_mode="HTML",
    )

@router.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "🧪 <b>How to use Zed SNI Scanner</b>\n\n"
        "<b>Test:</b>\n<code>/test google.com</code>\n\n"
        "<b>Monitor:</b>\n<code>/monitor google.com</code>\n\n"
        "<b>View monitoring:</b>\n<code>/monitored</code>\n\n"
        "<b>Stop monitoring:</b>\n<code>/unmonitor google.com</code>\n\n"
        "<b>Scan network:</b>\n<code>/scan</code>\n\n"
        "<b>View stats:</b>\n<code>/stats google.com</code>\n\n"
        "<b>Share a working host:</b>\n<code>/share mtn mtnid.mtn.zm</code>\n\n"
        "<b>Top community hosts:</b>\n<code>/top_zm</code>\n\n"
        "🟢 ACTIVE = Connection successful\n"
        "🟡 UNSTABLE = Partial connection\n"
        "🔴 DEAD = Connection failed\n\n"
        "⏱️ Manual test limit: 5 tests per user every 60 seconds.",
        parse_mode="HTML",
    )

@router.message(Command("share"))
async def share_command(message: Message):
    parts = message.text.split(maxsplit=2)
    if len(parts) != 3:
        response = await message.answer(
            "❌ <b>Usage error.</b>\n\n"
            "Use format:\n<code>/share [network] [hostname]</code>\n\n"
            "Example:\n<code>/share mtn mtnid.mtn.zm</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    network = parts[1].strip().lower()
    hostname = parts[2].strip()

    if network not in ["mtn", "airtel", "zamtel", "global"]:
        response = await message.answer(
            f"❌ <b>Invalid network.</b>\n\nAllowed networks: mtn, airtel, zamtel, global",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    success = share_community_host(hostname, network, message.from_user.id)

    if success:
        response = await message.answer(
            f"✅ <b>Host shared successfully!</b>\n\n"
            f"Network: <b>{network.capitalize()}</b>\n"
            f"Host: <code>{hostname}</code>\n\n"
            f"Use <code>/top_zm</code> to see all community-hosted SNI hosts.",
            parse_mode="HTML",
        )
    else:
        response = await message.answer(
            f"⚠️ <b>Already shared.</b>\n\n"
            f"<code>{hostname}</code> has already been shared for {network.capitalize()}.",
            parse_mode="HTML",
        )
    asyncio.create_task(delete_later(response, 20))

@router.message(Command("top_zm"))
async def top_zm_command(message: Message):
    top_hosts = get_top_community_hosts(5)
    if not top_hosts:
        response = await message.answer(
            "📭 <b>No community hosts yet.</b>\n\n"
            "Be the first to share a working SNI host!\n"
            "Use: <code>/share mtn mtnid.mtn.zm</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    text = "🏆 <b>TOP COMMUNITY VERIFIED HOSTS</b>\n\n"
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for index, item in enumerate(top_hosts):
        medal = medals[index] if index < 5 else f"{index+1}."
        text += f"{medal} <code>{item['hostname']}</code>\n"
        text += f"   📱 Network: <b>{item['network'].capitalize()}</b>\n"
        text += f"   👥 Shares: {item['share_count']}\n"
        text += f"   🕒 Last shared: {item['last_shared_at']}\n\n"

    response = await message.answer(text, parse_mode="HTML")
    asyncio.create_task(delete_later(response, 30))

@router.message(Command("stats"))
async def stats_command(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) != 2:
        response = await message.answer(
            "❌ <b>Missing hostname.</b>\n\nUse:\n<code>/stats google.com</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    hostname = parts[1].strip()
    stats = get_hostname_stats(hostname)

    if stats is None:
        response = await message.answer(
            f"📊 <b>No data for {hostname}</b>\n\n"
            f"Use <code>/test {hostname}</code> to start collecting data.",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    avg_lat = f"{stats['avg_latency']} ms" if stats['avg_latency'] else "N/A"
    best_lat = f"{stats['best_latency']} ms" if stats['best_latency'] else "N/A"
    worst_lat = f"{stats['worst_latency']} ms" if stats['worst_latency'] else "N/A"
    emoji = "🟢" if stats['uptime_percent'] >= 95 else "🟡" if stats['uptime_percent'] >= 70 else "🔴"

    text = (
        f"📊 <b>Stats for {hostname}</b>\n\n"
        f"{emoji} Uptime: <b>{stats['uptime_percent']}%</b>\n"
        f"🧪 Total tests: {stats['total_tests']}\n"
        f"✅ Active tests: {stats['active_tests']}\n\n"
        f"⚡ Average latency: <b>{avg_lat}</b>\n"
        f"🚀 Best latency: {best_lat}\n"
        f"🐌 Worst latency: {worst_lat}\n\n"
        f"🕒 Last checked: {stats['last_check']}"
    )
    response = await message.answer(text, parse_mode="HTML")
    asyncio.create_task(delete_later(response, 30))

@router.message(Command("monitor"))
async def monitor_command(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) != 2:
        response = await message.answer(
            "❌ <b>Missing hostname.</b>\n\nUse:\n<code>/monitor google.com</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    hostname = parts[1].strip()
    if "://" in hostname or "/" in hostname:
        response = await message.answer(
            "❌ Please enter a hostname only.\n\nExample:\n<code>/monitor google.com</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    status_message = await message.answer(
        f"🔎 Checking <code>{hostname}</code> before monitoring...",
        parse_mode="HTML",
    )

    try:
        result = await test_hostname(hostname)
        latency_val = int(round(result["latency_ms"])) if isinstance(result["latency_ms"], (int, float)) else None
        save_result(
            hostname=result["hostname"],
            status=result["status"],
            dns=result["dns"],
            tcp=result["tcp"],
            tls=result["tls"],
            https=result["https"],
            latency_ms=latency_val,
        )
        add_monitored_host(hostname)

        icon = {"ACTIVE": "🟢", "UNSTABLE": "🟡", "DEAD": "🔴", "ERROR": "⚪"}.get(result["status"], "⚪")
        latency_str = f"{result['latency_ms']} ms" if result["latency_ms"] is not None else "N/A"

        await status_message.edit_text(
            f"🔄 <b>Monitoring enabled</b>\n\n"
            f"🌐 <code>{hostname}</code>\n"
            f"{icon} Current status: <b>{result['status']}</b>\n"
            f"⚡ Latency: {latency_str}\n\n"
            f"Checks every 5 minutes.",
            parse_mode="HTML",
        )
    except Exception as error:
        print(f"Monitor setup error for {hostname}: {error}")
        await status_message.edit_text("❌ <b>Could not start monitoring.</b>\n\nHost could not be tested.", parse_mode="HTML")

    asyncio.create_task(delete_later(status_message, 20))

@router.message(Command("unmonitor"))
async def unmonitor_command(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) != 2:
        response = await message.answer(
            "❌ <b>Missing hostname.</b>\n\nUse:\n<code>/unmonitor google.com</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    hostname = parts[1].strip()
    remove_monitored_host(hostname)

    response = await message.answer(
        f"🛑 Monitoring stopped for:\n<code>{hostname}</code>",
        parse_mode="HTML",
    )
    asyncio.create_task(delete_later(response, 20))

@router.message(Command("monitored"))
async def monitored_command(message: Message):
    hosts = get_monitored_hosts()
    if not hosts:
        response = await message.answer(
            "📋 <b>Monitored Hosts</b>\n\nNo hostnames are currently being monitored.",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(response, 20))
        return

    text = "📋 <b>MONITORED HOSTS</b>\n\n"
    for row in hosts:
        (host_id, hostname, network, enabled, last_status, last_latency, last_checked) = row
        icon = {"ACTIVE": "🟢", "UNSTABLE": "🟡", "DEAD": "🔴", None: "⚪"}.get(last_status, "⚪")
        latency = f"{last_latency}ms" if last_latency is not None else "N/A"
        text += f"{icon} <code>{hostname}</code>\n"
        text += f"   ⚡ {latency}\n"
        text += f"   Last check: {last_checked or 'Pending'}\n\n"

    response = await message.answer(text, parse_mode="HTML")
    asyncio.create_task(delete_later(response, 20))

@router.callback_query(F.data == "network")
async def choose_network(callback: CallbackQuery):
    await callback.message.edit_text(
        "🇿🇲 <b>Select a Zambian network</b>",
        reply_markup=network_selection_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()

@router.callback_query(F.data.startswith("net:"))
async def network_selected(callback: CallbackQuery):
    network = callback.data.split(":", 1)[1]
    await callback.message.edit_text(
        f"📱 Selected network: <b>{network}</b>\n\nReady for diagnostics.",
        reply_markup=main_menu(),
        parse_mode="HTML",
    )
    await callback.answer()

@router.callback_query(F.data == "test")
async def test_prompt(callback: CallbackQuery):
    await callback.message.answer(
        "🧪 Send the hostname you want to test.\n\nExample:\n<code>/test google.com</code>",
        parse_mode="HTML",
    )
    await callback.answer()

@router.message(Command("test"))
async def test_command(message: Message):
    user_id = message.from_user.id
    if not rate_limit_ok(user_id):
        warning = await message.answer(
            "⏳ <b>Slow down.</b>\n\nYou've reached the limit of 5 tests per minute.",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(message, 20))
        asyncio.create_task(delete_later(warning, 20))
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) != 2:
        response = await message.answer(
            "❌ <b>Missing hostname.</b>\n\nUse:\n<code>/test google.com</code>",
            parse_mode="HTML",
        )
        asyncio.create_task(delete_later(message, 20))
        asyncio.create_task(delete_later(response, 20))
        return

    hostname = parts[1].strip()
    status_message = await message.answer(
        f"🔎 Testing <code>{hostname}</code>...",
        parse_mode="HTML",
    )
    asyncio.create_task(delete_later(message, 20))

    try:
        result = await test_hostname(hostname)
        latency_val = int(round(result["latency_ms"])) if isinstance(result["latency_ms"], (int, float)) else None
        save_result(
            hostname=result["hostname"],
            status=result["status"],
            dns=result["dns"],
            tcp=result["tcp"],
            tls=result["tls"],
            https=result["https"],
            latency_ms=latency_val,
        )
        icon = {"ACTIVE": "🟢", "UNSTABLE": "🟡", "DEAD": "🔴", "ERROR": "⚪"}.get(result["status"], "⚪")
        d, tcp, tls, https = "✓" if result['dns'] else "✗", "✓" if result['tcp'] else "✗", "✓" if result['tls'] else "✗", "✓" if result['https'] else "✗"
        latency_str = f"{result['latency_ms']} ms" if result["latency_ms"] is not None else "N/A"

        await status_message.edit_text(
            f"🧪 <code>{result['hostname']}</code>\n\n"
            f"{icon} <b>{result['status']}</b> · {latency_str}\n\n"
            f"DNS {d}  TCP {tcp}  TLS {tls}  HTTPS {https}",
            parse_mode="HTML",
        )
    except Exception as error:
        print(f"Test error for {hostname}: {error}")
        await status_message.edit_text(
            "⚪ <b>Test failed</b>\n\nThe hostname could not be tested.",
            parse_mode="HTML",
        )

    asyncio.create_task(delete_later(status_message, 20))

@router.callback_query(F.data == "status")
async def status(callback: CallbackQuery):
    rankings = get_top_hostnames(5)
    text = "📊 <b>ZED SNI SCANNER</b>\n\n🟢 Core bot: Online\n🟢 Hostname testing: Available\n🟢 Database: Recording results\n\n🏆 <b>TOP HOSTNAMES</b>\n\n"

    if not rankings:
        text += "No test results available yet."
    else:
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        for index, item in enumerate(rankings):
            medal = medals[index]
            latency = f"{item['average_latency']}ms" if item["average_latency"] is not None else "N/A"
            text += (
                f"{medal} <code>{item['hostname']}</code>\n"
                f"   🟢 Success: {item['success_rate']}%\n"
                f"   ⚡ Avg latency: {latency}\n"
                f"   🧪 Tests: {item['total_tests']}\n\n"
            )

    await callback.message.edit_text(text, reply_markup=main_menu(), parse_mode="HTML")
    await callback.answer()

@router.message(Command("scan"))
async def scan_command(message: Message):
    await message.answer(
        "🇿🇲 <b>Select a Zambian network to scan for active SNI hosts:</b>",
        reply_markup=network_selection_keyboard(),
        parse_mode="HTML",
    )

async def run_network_scan(message: Message, network_label: str, hostnames: list):
    status_msg = await message.answer(
        f"🔎 Scanning <b>{network_label}</b> network for active SNI hosts and open ports...\n\nTesting {len(hostnames)} hostnames. Please wait...",
        parse_mode="HTML",
    )

    results = []
    for i, host in enumerate(hostnames):
        await status_msg.edit_text(
            f"🔎 Testing <b>{host}</b> ({i+1}/{len(hostnames)})...",
            parse_mode="HTML"
        )

        try:
            port_data = await scan_multiport(host)

            has_tls = any(p["active"] and p["type"] == "TLS/SNI" for p in port_data)
            has_tcp = any(p["active"] and p["type"] == "TCP-Only" for p in port_data)
            status = "ACTIVE" if has_tls else "UNSTABLE" if has_tcp else "DEAD"

            save_result(
                hostname=host,
                status=status,
                dns=True if status != "DEAD" else False,
                tcp=has_tcp or has_tls,
                tls=has_tls,
                https=has_tls,
                latency_ms=None,
                network=network_label,
            )

            if status != "DEAD":
                tls_ports = [str(p["port"]) for p in port_data if p["active"] and p["type"] == "TLS/SNI"]
                tcp_ports = [str(p["port"]) for p in port_data if p["active"] and p["type"] == "TCP-Only"]
                
                port_str = ""
                if tls_ports:
                    port_str += "TLS: " + ", ".join(tls_ports)
                    if tcp_ports:
                        port_str += " | TCP: " + ", ".join(tcp_ports)
                else:
                    port_str += "TCP: " + ", ".join(tcp_ports)
                
                results.append(f"✅ <code>{host}</code> (Ports: {port_str})")
            else:
                results.append(f"❌ <code>{host}</code> (Dead)")

        except Exception as e:
            results.append(f"❌ <code>{host}</code> (Error)")
            print(f"Multi-port scan error for {host}: {e}")
        
        await asyncio.sleep(0.5)

    working_hosts = [r for r in results if "✅" in r]
    text = f"📊 <b>Scan complete for {network_label}</b>\n\n"
    if working_hosts:
        text += f"✅ <b>Working SNI hosts ({len(working_hosts)}):</b>\n"
        for w in working_hosts:
            text += f"{w}\n"
        text += "\n"
    else:
        text += "❌ No active hosts found for this network.\n\n"

    text += f"📝 Total tested: {len(results)}\n"
    text += f"🟢 Active: {len(working_hosts)}"

    await status_msg.edit_text(text, parse_mode="HTML")
    asyncio.create_task(delete_later(status_msg, 30))

@router.callback_query(F.data == "scan_mtn")
async def scan_mtn(callback: CallbackQuery):
    await callback.answer()
    asyncio.create_task(run_network_scan(callback.message, "MTN Zambia", NETWORK_HOSTNAMES.get("mtn", [])))

@router.callback_query(F.data == "scan_airtel")
async def scan_airtel(callback: CallbackQuery):
    await callback.answer()
    asyncio.create_task(run_network_scan(callback.message, "Airtel Zambia", NETWORK_HOSTNAMES.get("airtel", [])))

@router.callback_query(F.data == "scan_zamtel")
async def scan_zamtel(callback: CallbackQuery):
    await callback.answer()
    asyncio.create_task(run_network_scan(callback.message, "Zamtel Zambia", NETWORK_HOSTNAMES.get("zamtel", [])))

@router.callback_query(F.data == "scan_custom")
async def scan_custom_prompt(callback: CallbackQuery):
    await callback.answer()
    await callback.message.edit_text(
        "📝 <b>Custom Network Scan</b>\n\n"
        "Please type the hostnames you want to test (separated by spaces, commas, or new lines).\n\n"
        "Example:\n<code>myvpn.com api.mysite.com</code>\n\n"
        "Send your list now.",
        parse_mode="HTML",
    )
    user_custom_scan[callback.from_user.id] = True

@router.message(F.text & ~F.text.startswith("/"))
async def handle_custom_hostname(message: Message):
    user_id = message.from_user.id
    if user_id in pending_sni:
        await deliver_server(message, message.text.strip())
        return
    if user_id not in user_custom_scan:
        return

    del user_custom_scan[user_id]
    hostnames = [h.strip() for h in re.split(r'[\n\s,]+', message.text.strip()) if h.strip()]

    if not hostnames:
        await message.answer("❌ No valid hostnames provided. Please try again.", parse_mode="HTML")
        return

    if len(hostnames) > 20:
        await message.answer("⚠️ Too many hostnames! Please limit to 20 or fewer.", parse_mode="HTML")
        return

    # SAFETY CHANGE: Split into two lines so your phone's browser doesn't cut it off!
    scan_task = run_network_scan(message, "Custom Network", hostnames)
    asyncio.create_task(scan_task)

def inject_sni(details, kind, sni):
    """Compile user's own SNI/bug host into delivered config. Bot never supplies one."""
    if not sni:
        return details
    import base64, json as _json
    out=details
    if kind=="vless":
        def fix(m):
            url=m.group(0)
            for param in ("sni","host"):
                if re.search(rf"[?&]{param}=",url):
                    url=re.sub(rf"([?&]{param}=)[^&\s]*",rf"\g<1>{sni}",url)
                else:
                    url+=("&" if "?" in url else "?")+f"{param}={sni}"
            return url
        out=re.sub(r"vless://[^\s]+",fix,out)
    elif kind=="vmess":
        def fix(m):
            try:
                data=_json.loads(base64.b64decode(m.group(1)+"==").decode())
                data["sni"]=sni; data["host"]=sni
                return "vmess://"+base64.b64encode(_json.dumps(data).encode()).decode()
            except Exception:
                return m.group(0)
        out=re.sub(r"vmess://([A-Za-z0-9+/=]+)",fix,out)
    return out+f"\nSNI / Bug Host: {sni}"

async def deliver_server(message, sni):
    uid=message.from_user.id
    kind,country=pending_sni.pop(uid)
    if sni and not re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}",sni):
        await message.answer("❌ That doesn't look like a valid SNI host. Start again with Create Server."); return
    pooled=take_pool(kind,country)
    if not pooled:
        st=pool_status(); print(f"POOL EMPTY request {kind}/{country} status={st}")
        await message.answer(f"📭 <b>Out of stock</b>\nNo {kind.upper()} {country.title()} servers left right now. New batch is being prepared — check back soon. Your daily limit was not used.",parse_mode="HTML"); return
    daily_mark(uid,time.strftime("%Y-%m-%d"))
    details=inject_sni(pooled['details'],kind,sni or None)
    import html as _h
    await message.answer(f"✅ <b>Server ready!</b>\nType: {kind.upper()} · {country.title()}\nValid ~7 days from creation.\n\n<pre>{_h.escape(details)}</pre>",parse_mode="HTML")

@router.callback_query(F.data=="create")
async def create_cb(c: CallbackQuery):
    await c.message.answer("🚀 <b>Create Server</b>\nChoose type:",reply_markup=create_type_keyboard(),parse_mode="HTML"); await c.answer()
@router.callback_query(F.data.startswith("create_"))
async def create_type_cb(c: CallbackQuery):
    kind=c.data.split("_",1)[1]
    await c.message.answer(f"Choose country for <b>{kind.upper()}</b>:",reply_markup=create_country_keyboard(kind),parse_mode="HTML"); await c.answer()
@router.callback_query(F.data.startswith("mk_"))
async def mk_cb(c: CallbackQuery):
    _,kind,country=c.data.split("_",2)
    uid=c.from_user.id; today=time.strftime("%Y-%m-%d")
    if daily_used(uid,today):
        await c.message.answer("⏳ Limit: 1 server per day. Try tomorrow."); await c.answer(); return
    pending_sni[uid]=(kind,country)
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭️ Skip — no SNI",callback_data="sni_skip")]])
    await c.message.answer(f"🔧 <b>{kind.upper()} {country.title()}</b>\n\nSend your own <b>SNI / bug host</b> and I'll compile it into your config.\nOr tap Skip to get the server as-is.",reply_markup=kb,parse_mode="HTML")
    await c.answer()
@router.callback_query(F.data=="sni_skip")
async def sni_skip_cb(c: CallbackQuery):
    if c.from_user.id not in pending_sni:
        await c.answer("Start again with Create Server."); return
    await c.answer()
    uid=c.from_user.id; kind,country=pending_sni.pop(uid)
    pooled=take_pool(kind,country)
    if not pooled:
        print(f"POOL EMPTY request {kind}/{country} status={pool_status()}")
        await c.message.answer(f"📭 <b>Out of stock</b>\nNo {kind.upper()} {country.title()} servers left right now. New batch is being prepared — check back soon. Your daily limit was not used.",parse_mode="HTML"); return
    daily_mark(uid,time.strftime("%Y-%m-%d"))
    import html as _h
    await c.message.answer(f"✅ <b>Server ready!</b>\nType: {kind.upper()} · {country.title()}\nValid ~7 days from creation.\n\n<pre>{_h.escape(pooled['details'])}</pre>",parse_mode="HTML")
@router.message(Command("addpool"))
async def addpool_cmd(message: Message):
    if str(message.from_user.id)!=os.getenv("ADMIN_ID",""):
        await message.answer(f"⛔ Not admin. Your Telegram ID: {message.from_user.id}"); return
    parts=message.text.split(maxsplit=3)
    if len(parts)<4:
        await message.answer("Usage: /addpool vless germany <details>"); return
    add_pool(parts[1].lower(),parts[2].lower(),parts[3]); await message.answer(f"✅ Added to pool. Status: {pool_status()}")
    from collections import Counter as _Counter
    from bot.announce import announce_new_servers
    asyncio.create_task(announce_new_servers(message.bot,_Counter({(parts[1].lower(),parts[2].lower()):1})))
@router.message(Command("poolstatus"))
async def poolstatus_cmd(message: Message):
    if str(message.from_user.id)!=os.getenv("ADMIN_ID",""):
        await message.answer(f"⛔ Not admin. Your Telegram ID: {message.from_user.id}"); return
    await message.answer(f"📦 Pool: {pool_status()}")
