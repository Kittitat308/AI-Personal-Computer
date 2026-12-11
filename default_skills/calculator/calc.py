"""Works out an arithmetic expression: numbers, + - * / **, sqrt() and brackets only.
Parsed with ast (never eval) and computed with Decimal, so 0.1+0.2 is 0.3 as on a calculator."""
import ast
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext

MAX_EXPONENT = 100      # 2**100 is fine; 9**9**9 would hang the machine
MAX_DIGITS = 30         # larger answers are too long to say
DECIMALS = 4

OPERATORS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}


class CalcError(Exception):
    """The expression cannot be worked out; the message is the spoken answer."""


def _value(node: ast.AST) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _value(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt"
            and len(node.args) == 1 and not node.keywords):
        value = _value(node.args[0])
        if value < 0:
            raise CalcError("ถอดรากของเลขติดลบไม่ได้ครับ")
        return value.sqrt()
    if isinstance(node, ast.BinOp):
        left, right = _value(node.left), _value(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise CalcError("ตัวเลขใหญ่เกินไปครับ")
            return left ** right
        if type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](left, right)
    raise CalcError("คำนวณได้แค่บวก ลบ คูณ หาร ยกกำลัง และรากที่สองครับ")


def _say(value: Decimal) -> str:
    """6, 2.5, 0.3333, 1,234,567"""
    value = value.quantize(Decimal(1).scaleb(-DECIMALS)).normalize()
    if value == value.to_integral_value():
        value = value.quantize(Decimal(1))
    text = f"{value:,f}"
    return "0" if text == "-0" else text


def calculate(expression: str) -> str:
    text = expression.strip().replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", "")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        raise CalcError("สูตรนี้คำนวณไม่ได้ครับ") from None
    with localcontext() as context:
        context.prec = 50
        try:
            value = _value(tree.body)
        except (DivisionByZero, ZeroDivisionError):
            raise CalcError("หารด้วยศูนย์ไม่ได้ครับ") from None
        except InvalidOperation:
            raise CalcError("สูตรนี้คำนวณไม่ได้ครับ") from None
    if value.adjusted() >= MAX_DIGITS:
        raise CalcError("ตัวเลขใหญ่เกินไปครับ")
    return _say(value)
