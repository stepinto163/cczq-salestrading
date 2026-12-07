"""组合筛选期望来自真实DM和测试输入，不复用服务端筛选实现。"""
from decimal import Decimal

from .oracle import matches


def expected_ids(fixtures, references, owner_names, attributes, conditions):
    groups = {}
    for condition in conditions:
        groups.setdefault(condition['field'], []).append(condition)

    def match(quote, condition):
        field = condition['field']
        code = quote['securityId']
        if field == 'bondSearchText':
            candidates = [code, references[code]['securityName']]
        elif field == 'institutionName':
            candidates = [quote.get(field)]
        elif field == 'ownerSearchText':
            candidates = [owner_names[quote['ownerUserId']]]
        else:
            actual = (Decimal(str(quote['price'])) if field == 'price' else
                      quote.get(field) if field in ('securityId', 'quoteType') else
                      attributes[code].get(field))
            return matches(actual, condition['operator'], condition['value'])
        return any(str(condition['value']).casefold() in str(value).casefold()
                   for value in candidates if value is not None)

    return {identifier for identifier, quote in fixtures.items()
            if all(any(match(quote, condition) for condition in alternatives)
                   for alternatives in groups.values())}


def mixed_cases(attributes, bond_code, institution_name, owner_name, boundary_price, alternatives=None):
    def condition(field, value, operator='EQ'):
        return {'field': field, 'operator': operator, 'value': value}

    base = [condition('bondSearchText', bond_code, 'CONTAINS'),
            condition('institutionName', institution_name, 'CONTAINS'),
            condition('ownerSearchText', owner_name, 'CONTAINS')]
    price = Decimal(str(boundary_price))
    cases = []
    gaps = []
    combined = list(base)
    # 同一基准样本逐个加入条件，避免空交集掩盖未执行的筛选。
    for field in ('bondRating', 'issuerRating', 'region', 'city', 'district'):
        value = attributes[bond_code].get(field)
        if value is None:
            gaps.append(field + ': 当前基准DM样本缺值，未验证正向组合')
            continue
        positive = condition(field, [value], 'IN')
        cases.append(('mixed-' + field, base + [positive]))
        # 使用协议允许的、与样本不同的值验证负例。
        other = (('AA' if value != 'AA' else 'AAA') if 'Rating' in field else
                 (alternatives or {}).get(field))
        if other is None or other == value:
            gaps.append(field + ': 缺少另一合法选项，未验证反向组合')
        else:
            cases.append(('mixed-' + field + '-miss', base + [condition(field, other)]))
        combined.append(positive)
    for label, low, high in [('lower', price, price + 1), ('upper', price - 1, price),
                             ('equal', price, price), ('miss', price + Decimal('0.0001'), price + 1)]:
        cases.append(('priceBoundary-' + label, base + [condition('quoteType', '1'),
                      condition('price', [str(low), str(high)], 'BETWEEN')]))
    cases.append(('priceTypeConflict', base + [condition('quoteType', '2')]))
    cases.append(('mixed-all', combined + [condition('quoteType', '1'),
                  condition('price', [str(price), str(price)], 'BETWEEN')]))
    return cases, gaps
