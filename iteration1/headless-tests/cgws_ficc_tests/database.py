"""数据库只读访问；表名严格引用，值使用绑定参数。"""
import json
import re
from decimal import Decimal
import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor


class Database:
    def __init__(self, configuration, timeout_millis):
        self.schema = configuration.get("schema", "public")
        self.connection = psycopg2.connect(configuration["dsn"], connect_timeout=5)
        self.connection.set_session(readonly=True, autocommit=True)
        with self.connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = %s", (timeout_millis,))

    def rows(self, query, parameters=()):
        with self.connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(query, parameters)
            return [dict(row) for row in cursor.fetchall()]

    def table(self, name):
        return sql.Identifier(self.schema, name)

    def columns(self, table):
        return {r["column_name"] for r in self.rows(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
            (self.schema, table))}

    def samples(self, limit, preferred):
        columns = self.columns("onshore_bond_filter")
        required = {"bond_code", "deleted", "expired"}
        if not required.issubset(columns):
            raise ValueError("DM筛选表缺列: " + str(sorted(required - columns)))
        table = self.table("onshore_bond_filter")
        query = sql.SQL("SELECT * FROM {} WHERE deleted=0 AND expired=0 AND bond_code IS NOT NULL ").format(table)
        selected = []
        if preferred:
            selected = self.rows(query + sql.SQL("AND bond_code IN ({}) LIMIT %s").format(
                sql.SQL(",").join(sql.Placeholder() for _ in preferred)), tuple(preferred) + (limit,))
        selected += self.rows(query + sql.SQL("ORDER BY bond_uni_code LIMIT %s"), (limit,))
        # 每种关键数据至少选一个真实候选；缺样本仍记覆盖缺口，不写入DM造数。
        strata = {"embedded_option": [0, 1, 2, None], "liquidity_score": [0, 3, 5, 10, 25, 30, 35, 50, 55, 60, 70, 80, 85, 90, 95, 100, None],
                  "bond_filter_type": [1, 3, 6, 7, 9, 13, 18, 19, 20, 21, 22, 23],
                  "com_ext_rating_filter_mapping": [1, 2, 3, 4, 5, 999, None],
                  "bond_ext_rating_filter_mapping": [1, 2, 3, 4, 5, 999, None]}
        gaps = []
        for field, values in strata.items():
            if field not in columns:
                gaps.append({"field": field, "reason": "DM缺列"})
                continue
            for value in values:
                if any(row.get(field) == value for row in selected):
                    continue
                predicate = sql.SQL("{} IS NULL").format(sql.Identifier(field)) if value is None else sql.SQL("{}=%s").format(sql.Identifier(field))
                try:
                    found = self.rows(query + sql.SQL("AND ") + predicate + sql.SQL(" LIMIT 1"), () if value is None else (value,))
                except psycopg2.errors.QueryCanceled:
                    gaps.append({"field": field, "value": value, "reason": "抽样超过SQL期限；不增加压力重试"})
                    continue
                selected.extend(found)
                if not found:
                    gaps.append({"field": field, "value": value, "reason": "当前存续DM无匹配样本"})
        unique = {}
        for row in selected:
            code = str(row["bond_code"]).strip()
            if code in unique and unique[code] != row:
                gaps.append({"field": "bond_code", "value": code, "reason": "DM同代码多行，待确认唯一性"})
                unique[code] = None
                continue
            unique.setdefault(code, row)
        return [row for row in unique.values() if row is not None], gaps

    def by_client_id(self, client_id):
        return self.rows(sql.SQL("SELECT id FROM {} WHERE client_id=%s").format(self.table("quotes")), (client_id,))

    def regions(self, row):
        issuer = self.rows(sql.SQL("SELECT province_uni_code,city_uni_code FROM {} WHERE com_uni_code=%s AND deleted=0 LIMIT 2").format(self.table("com_basic")), (row.get("com_uni_code"),))
        if len(issuer) != 1:
            return {}
        result = {}
        for field, key in (("region", issuer[0]["province_uni_code"]), ("city", issuer[0]["city_uni_code"]), ("district", row.get("district_uni_code"))):
            areas = self.rows(sql.SQL("SELECT DISTINCT administrative_code FROM {} WHERE area_uni_code=%s AND deleted=0").format(self.table("area_info")), (key,))
            result[field] = str(areas[0]["administrative_code"]) if len(areas) == 1 and areas[0]["administrative_code"] else None
        result["regionCode"] = result.get("region")
        return result

    def quote(self, quote_id):
        rows = self.rows(sql.SQL("SELECT * FROM {} WHERE id=%s").format(self.table("quotes")), (quote_id,))
        return rows[0] if rows else None

    def history(self, quote_id):
        return self.rows(sql.SQL("SELECT * FROM {} WHERE quote_id=%s").format(self.table("quote_history_daily")), (quote_id,))

    def close(self):
        self.connection.close()


def decode(value):
    return json.loads(value) if isinstance(value, str) else value


def json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(type(value).__name__)
