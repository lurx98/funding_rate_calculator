#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
币安合约资金费率收益计算器
用于计算做空持仓的资金费率收益统计
支持现货-合约对冲套利策略优化
"""

import requests
from datetime import datetime
from collections import defaultdict
import json
import statistics


class FundingRateCalculator:
    def __init__(self, symbol="XAGUSDT"):
        self.api_url = "https://www.binance.com/bapi/futures/v1/public/future/common/get-funding-rate-history"
        self.symbol = symbol

    def get_earliest_price(self, max_records=1000):
        """
        获取历史数据中最早的标记价格

        Args:
            max_records: 最大获取记录数

        Returns:
            tuple: (最早价格, 最早日期) 或 (None, None)
        """
        try:
            print(f"🔄 正在获取历史数据以确定最早价格...")

            all_data = []
            page = 1
            rows = 100

            while True:
                result = self.fetch_funding_rate_history(page=page, rows=rows)

                if not result or 'data' not in result:
                    break

                data = result.get('data', [])
                total = result.get('total', 0)

                if not data:
                    break

                all_data.extend(data)

                # 判断是否还有下一页或已达到最大记录数
                if len(all_data) >= total or len(all_data) >= max_records:
                    break

                page += 1

            if not all_data:
                return None, None

            # 找到最早的记录（calcTime最小的）
            earliest_record = min(all_data, key=lambda x: x['calcTime'])
            earliest_price = float(earliest_record['markPrice'])
            earliest_date = datetime.fromtimestamp(earliest_record['calcTime'] / 1000).strftime('%Y-%m-%d %H:%M:%S')

            return earliest_price, earliest_date

        except Exception as e:
            print(f"❌ 获取最早价格失败: {e}")
            return None, None

    def fetch_funding_rate_history(self, page=1, rows=100):
        """
        获取资金费率历史数据

        Args:
            page: 页码
            rows: 每页数据条数

        Returns:
            dict: API返回的数据
        """
        payload = {
            "page": page,
            "rows": rows,
            "symbol": self.symbol
        }

        headers = {
            "Content-Type": "application/json"
        }

        try:
            response = requests.post(self.api_url, json=payload, headers=headers, timeout=10)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            print(f"❌ API请求失败: {e}")
            return None

    def calculate_funding_fee(self, position_size, funding_rate, mark_price, is_short=True):
        """
        计算单次资金费用

        Args:
            position_size: 持仓数量 (XAG)
            funding_rate: 资金费率 (字符串格式)
            mark_price: 标记价格 (字符串格式)
            is_short: 是否做空 (True=做空, False=做多)

        Returns:
            float: 资金费用 (正数=收入, 负数=支出)
        """
        position_value = position_size * float(mark_price)
        fee = position_value * float(funding_rate)

        # 做空时: 资金费率为正则收取费用, 为负则支付费用
        # 做多时: 资金费率为正则支付费用, 为负则收取费用
        if is_short:
            return fee  # 做空收益 = 费率 × 持仓价值
        else:
            return -fee  # 做多收益 = -费率 × 持仓价值

    def group_by_day(self, data_list):
        """按天分组"""
        grouped = defaultdict(list)
        for item in data_list:
            timestamp = item['calcTime'] / 1000  # 毫秒转秒
            date = datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d')
            grouped[date].append(item)
        return dict(sorted(grouped.items()))

    def group_by_week(self, data_list):
        """按周分组 (周一到周日)"""
        grouped = defaultdict(list)
        for item in data_list:
            timestamp = item['calcTime'] / 1000
            dt = datetime.fromtimestamp(timestamp)
            # ISO周: 周一为一周的开始
            year, week, _ = dt.isocalendar()
            week_key = f"{year}年第{week}周"
            grouped[week_key].append(item)
        return dict(sorted(grouped.items()))

    def group_by_month(self, data_list):
        """按自然月分组"""
        grouped = defaultdict(list)
        for item in data_list:
            timestamp = item['calcTime'] / 1000
            month = datetime.fromtimestamp(timestamp).strftime('%Y年%m月')
            grouped[month].append(item)
        return dict(sorted(grouped.items()))

    def calculate_statistics(self, position_size, is_short=True, max_records=1000):
        """
        计算资金费率统计

        Args:
            position_size: 持仓数量
            is_short: 是否做空
            max_records: 最大获取记录数，默认1000条

        Returns:
            dict: 统计结果
        """
        print(f"🔄 正在获取 {self.symbol} 的资金费率历史数据...")

        all_data = []
        page = 1
        rows = 100

        while True:
            result = self.fetch_funding_rate_history(page=page, rows=rows)

            if not result or 'data' not in result:
                print(f"⚠️  第{page}页数据获取失败")
                break

            data = result.get('data', [])
            total = result.get('total', 0)

            if not data:
                print(f"✓ 第{page}页无数据")
                break

            all_data.extend(data)
            print(f"✓ 已获取第{page}页，共 {len(data)} 条记录 (总记录数: {total})")

            # 判断是否还有下一页或已达到最大记录数
            if len(all_data) >= total:
                print(f"✓ 已获取全部数据")
                break

            if len(all_data) >= max_records:
                print(f"✓ 已达到最大记录数限制 ({max_records} 条)")
                break

            page += 1

        if not all_data:
            print("❌ 未获取到任何数据")
            return None

        print(f"\n✓ 总共获取 {len(all_data)} 条资金费率记录")
        print(f"📊 开始计算收益...\n")

        # 计算每条记录的费用
        for item in all_data:
            fee = self.calculate_funding_fee(
                position_size,
                item['lastFundingRate'],
                item['markPrice'],
                is_short
            )
            item['fee'] = fee

        # 分组统计
        daily_stats = self.group_by_day(all_data)
        weekly_stats = self.group_by_week(all_data)
        monthly_stats = self.group_by_month(all_data)

        return {
            'all_data': all_data,
            'daily': daily_stats,
            'weekly': weekly_stats,
            'monthly': monthly_stats,
            'position_size': position_size,
            'is_short': is_short,
            'symbol': self.symbol
        }

    def print_report(self, stats):
        """打印统计报告"""
        if not stats:
            return

        position_direction = "做空" if stats['is_short'] else "做多"

        print("=" * 70)
        print(f"{'资金费率收益统计报告':^64}")
        print("=" * 70)
        # 从交易对中提取币种名称
        coin_name = stats['symbol'].replace("USDT", "").replace("BUSD", "")

        print(f"交易对: {stats['symbol']}")
        print(f"持仓数量: {stats['position_size']} {coin_name}")
        print(f"持仓方向: {position_direction}")
        print(f"数据条数: {len(stats['all_data'])} 条")
        print("=" * 70)

        # 每日统计
        print(f"\n【每日统计】")
        print("-" * 70)
        daily_total = 0
        for date, items in stats['daily'].items():
            daily_fee = sum(item['fee'] for item in items)
            daily_total += daily_fee
            print(f"{date}: {daily_fee:+.4f} USDT ({len(items)}次结算)")

        # 每周统计
        print(f"\n【每周统计】")
        print("-" * 70)
        weekly_total = 0
        for week, items in stats['weekly'].items():
            weekly_fee = sum(item['fee'] for item in items)
            weekly_total += weekly_fee
            # 获取该周的日期范围
            timestamps = [item['calcTime'] / 1000 for item in items]
            start_date = datetime.fromtimestamp(min(timestamps)).strftime('%m-%d')
            end_date = datetime.fromtimestamp(max(timestamps)).strftime('%m-%d')
            print(f"{week} ({start_date} ~ {end_date}): {weekly_fee:+.4f} USDT ({len(items)}次结算)")

        # 每月统计
        print(f"\n【每月统计】")
        print("-" * 70)
        monthly_total = 0
        for month, items in stats['monthly'].items():
            monthly_fee = sum(item['fee'] for item in items)
            monthly_total += monthly_fee
            print(f"{month}: {monthly_fee:+.4f} USDT ({len(items)}次结算)")

        # 总计
        total_fee = sum(item['fee'] for item in stats['all_data'])
        print("\n" + "=" * 70)
        print(f"{'总计收益':.<60} {total_fee:+.4f} USDT")
        print("=" * 70)

        # 额外信息
        if total_fee > 0:
            print(f"\n✓ 总收益为正，做空策略在此期间获利")
        elif total_fee < 0:
            print(f"\n⚠️  总收益为负，做空策略在此期间亏损")
        else:
            print(f"\n- 总收益为零")


def main():
    """主函数"""
    print("=" * 70)
    print(f"{'币安合约资金费率计算器':^64}")
    print("=" * 70)

    # 用户输入交易对
    symbol_input = input("\n请输入交易对 (直接回车默认 XAGUSDT): ").strip().upper()
    symbol = symbol_input if symbol_input else "XAGUSDT"

    # 从交易对中提取币种名称（用于显示）
    coin_name = symbol.replace("USDT", "").replace("BUSD", "")

    # 创建计算器实例
    calculator = FundingRateCalculator(symbol=symbol)

    # 选择输入方式
    print(f"\n请选择输入方式:")
    print(f"1. 输入持仓数量 ({coin_name})")
    print(f"2. 输入投入金额 (USDT)")

    choice = input("请选择 (1 或 2，直接回车默认为 1): ").strip()
    if not choice:
        choice = "1"

    position_size = 0

    if choice == "1":
        # 直接输入持仓数量
        try:
            position_size = float(input(f"请输入持仓数量 ({coin_name}): "))
            if position_size <= 0:
                print("❌ 持仓数量必须大于0")
                return
        except ValueError:
            print("❌ 输入无效，请输入数字")
            return

    elif choice == "2":
        # 输入投入金额，自动计算持仓数量
        try:
            investment_amount = float(input(f"请输入投入金额 (USDT): "))
            if investment_amount <= 0:
                print("❌ 投入金额必须大于0")
                return

            # 获取最早的历史价格
            earliest_price, earliest_date = calculator.get_earliest_price(max_records=1000)

            if earliest_price is None:
                print("❌ 无法获取历史价格，请稍后重试")
                return

            # 计算持仓数量
            position_size = investment_amount / earliest_price

            print(f"✓ 最早记录日期: {earliest_date}")
            print(f"✓ 最早标记价格: {earliest_price:.4f} USDT")
            print(f"✓ 计算得到持仓数量: {position_size:.4f} {coin_name}")
            print(f"✓ 持仓价值: {investment_amount:.2f} USDT")

        except ValueError:
            print("❌ 输入无效，请输入数字")
            return
    else:
        print("❌ 无效的选择")
        return

    # 计算统计数据 (做空，最多1000条记录)
    stats = calculator.calculate_statistics(position_size, is_short=True, max_records=1000)

    # 打印报告
    if stats:
        calculator.print_report(stats)
    else:
        print("❌ 统计计算失败")


if __name__ == "__main__":
    main()
