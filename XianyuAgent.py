import re
from typing import List, Dict, Optional
import os
from openai import OpenAI
from loguru import logger


VALID_INTENTS = {"price", "tech", "default", "no_reply", "safety"}
PRICE_AGREEMENT_HANDOFF_REPLY = "很高兴在价格上达成一致，先不要拍下哈，我这边通知真人卖家来对接和改价。"

PRICE_CONCESSION_PATTERNS = [
    r'可以.*(便宜|优惠|少|降|改价)',
    r'能.*(便宜|优惠|少|降|改价)',
    r'(?<!不)可以.{0,8}(小刀|刀一点|刀一下|刀)',
    r'(?<!不)能.{0,8}(小刀|刀一点|刀一下|刀)',
    r'(?<!不)可.{0,8}(小刀|刀一点|刀一下)',
    r'小刀.{0,8}(\d+|[一二两三四五六七八九零〇十百千万]+|一点|点|些|可以|行|能)?',
    r'到手价.{0,8}(再聊|可谈|可以聊|能聊|商量)',
    r'(?<!不)抹个?零.{0,6}(可以|行|吧|了)?',
    r'(?<!不)可以.{0,8}(去|抹).{0,4}(零头|尾数|零)',
    r'(?<!不)能.{0,8}(去|抹).{0,4}(零头|尾数|零)',
    r'(零头|尾数).{0,8}(给你|帮你|为你).{0,4}(抹|去)了?',
    r'(给你|帮你|为你).{0,4}(减|少|让|优惠).{0,4}(\d+|[一二两三四五六七八九零〇十百千万]+|一点|点|些)',
    r'(?<!不)(?<!不能)(减|少|让|优惠).{0,3}(你|个)?.{0,3}(\d+|[一二两三四五六七八九零〇十百千万]+|一点|点|些)',
    r'(到手|到手价).{0,8}(再)?(少|低|便宜|降|减).{0,4}(一点|点|些|\d+|[一二两三四五六七八九零〇十百千万]+)?',
    r'价格.{0,8}(松|低|少|降|减).{0,4}(一点|点|些|\d+|[一二两三四五六七八九零〇十百千万]+)?',
    r'(便宜|优惠|少|降)\s*\d+',
    r'少给你\s*\d+',
    r'给你少\s*\d+',
    r'改到\s*\d+',
    r'给你\s*\d+\s*吧?',
    r'(给你|帮你|为你).*(便宜|优惠|少|降|改价)',
    r'(拍下|下单).*(改价|优惠|少|降)',
]

SHIPPING_CONCESSION_PATTERNS = [
    r'(给你|帮你|为你).{0,8}免邮',
    r'含邮.{0,8}(给你|可以|行|拍|吧)?',
    r'可以.*包个?邮',
    r'包邮.*(拍|可以|行)',
    r'这个价.*包邮.*(可以|行)?',
    r'(顺丰|快递|邮费).*(我|卖家)?包了?',
    r'(运费|邮费|顺丰|快递).{0,8}算我的',
    r'(运费|邮费|顺丰|快递).{0,8}(我|卖家|这边|这头).{0,4}(掏|出|付|承担|补|贴|包)',
    r'(我|卖家|这边|这头).{0,4}(掏|出|付|承担|补|贴|包).{0,8}(运费|邮费|顺丰|快递)',
    r'(运费|邮费|顺丰|快递).{0,8}(我|卖家|这边)?(出|承担|付)',
    r'(我|卖家|这边).{0,8}(出|承担|付).{0,8}(运费|邮费|顺丰|快递)',
    r'(运费|邮费|顺丰|快递).{0,8}(我|卖家|这边|这头|给你).{0,4}(补|贴|免)',
    r'(我|卖家|这边|这头|这单).{0,8}(补|贴|免).{0,8}(运费|邮费|顺丰|快递|邮)',
    r'(给你|帮你|为你).{0,8}(补|贴|免).{0,8}(运费|邮费|邮|快递|顺丰)',
    r'(给你|帮你|为你).*(包邮|免邮)',
]

DISCOUNT_CONCESSION_PATTERNS = PRICE_CONCESSION_PATTERNS + SHIPPING_CONCESSION_PATTERNS


def normalize_intent(intent: str) -> str:
    """Normalize router/classifier output before dispatching."""
    if not isinstance(intent, str):
        return "default"
    normalized = intent.strip().lower()
    return normalized if normalized in VALID_INTENTS else "default"


def _constraint_token_to_bool(token: str) -> Optional[bool]:
    token = (token or "").strip().lower()
    if token in {"允许", "支持", "是", "可以", "true", "1", "yes", "on", "allow", "allowed"}:
        return True
    if token in {"不允许", "不支持", "否", "不可以", "false", "0", "no", "off", "deny", "denied"}:
        return False
    return None


def _read_constraint_value(item_desc: str, labels: List[str]) -> Optional[bool]:
    text = item_desc or ""
    token_pattern = r'(不允许|不支持|不可以|false|0|no|off|deny|denied|允许|支持|可以|true|1|yes|on|allow|allowed|是|否)'
    for label in labels:
        pattern = rf'{re.escape(label)}\s*[:：=]\s*{token_pattern}'
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return _constraint_token_to_bool(match.group(1))
    return None


def parse_trade_hard_constraints(item_desc: str) -> Dict[str, Optional[bool]]:
    return {
        "allow_bargain": _read_constraint_value(
            item_desc,
            ["议价", "允许议价", "allow_bargain", "bargain"],
        ),
        "allow_free_shipping": _read_constraint_value(
            item_desc,
            ["包邮", "允许包邮", "allow_free_shipping", "free_shipping"],
        ),
    }


def _no_discount_guard_reply(trigger_text: str) -> str:
    trigger_text = trigger_text or ""
    if re.search(r'顺丰', trigger_text):
        return "顺丰不包哈，标价可拍"
    if re.search(r'运费|邮费|快递', trigger_text):
        return "邮费不包哈，标价可拍"
    if re.search(r'包邮|免邮|含邮', trigger_text):
        return "不包邮哈，标价可拍"
    if re.search(r'便宜|减|少|降|低|优惠', trigger_text):
        return "价格不降哈，标价可拍"
    return "这个价不刀哈，标价可拍"


def _is_safe_no_discount_refusal(text: str) -> bool:
    text = text or ""
    text_compact = re.sub(r'\s+', '', text)
    safe_patterns = [
        r'(不|别|不要|不用|不能|不支持|没法|无法|不可以).{0,8}(便宜|优惠|少|降|包邮|免邮|含邮|改价|小刀|刀|减|让|抹|去)',
        r'(价格|价|这个价|这边).{0,10}(不降|不刀|不改|按页面|标价|底价)',
        r'(标价|页面价|这个价).{0,8}(可拍|能拍|直接拍)',
    ]
    return any(
        re.search(pattern, candidate)
        for candidate in (text, text_compact)
        for pattern in safe_patterns
    )


def _is_preservable_context_clause(text: str) -> bool:
    text = (text or "").strip()
    if not text or len(text) > 24:
        return False
    if re.search(r'^(可以|能)(看|按).{0,10}(页面|图|图片|照片|实物|描述)', text):
        return True
    if re.search(r'(拍下|下单|拍).{0,6}(改|优惠|少|降)', text):
        return False
    if re.search(r'^(这个|可以|能|到手|到手再|我|我承担|我掏|这单|给你|帮你|为你)', text):
        return False
    if re.search(r'承担|掏|贴点?$', text):
        return False
    price_or_concession_terms = (
        r'价|价格|标价|底价|可拍|便宜|优惠|少|低|降|包邮|免邮|含邮|改价|'
        r'小刀|刀|减|让|抹|零头|尾数|邮费|运费|顺丰'
    )
    return re.search(price_or_concession_terms, text) is None


def _preserved_prefix_from_concession_clause(text: str) -> Optional[str]:
    text = (text or "").strip()
    concession_start = re.search(
        r'顺丰|快递|运费|邮费|包邮|免邮|含邮|价格|价|给你|帮你|为你|'
        r'便宜|减|少|让|优惠|低|降|抹|小刀|刀',
        text,
    )
    if not concession_start:
        return None
    prefix = text[:concession_start.start()].strip(" ，,但不过")
    return prefix if _is_preservable_context_clause(prefix) else None


def _offline_boundary_reply(text: str) -> Optional[str]:
    text = text or ""
    text_compact = re.sub(r'\s+', '', text)
    candidates = (text, text_compact)
    if any(re.search(r'平台内|平台规则|平台下单|闲鱼|鱼上', candidate) for candidate in candidates):
        return None
    has_offline = any(re.search(r'线下|面交|同城自提|自提', candidate) for candidate in candidates)
    has_positive = any(
        re.search(r'(?<!不)(可以|能|支持|接受|同意|方便)', candidate)
        for candidate in candidates
    )
    if not (has_offline and has_positive):
        return None
    if any(re.search(r'验货|先验|再付款|后付', candidate) for candidate in candidates):
        return "验货按平台流程来哈，不做线下先验后付"
    return "自提/面交按平台规则来哈，平台内拍就行"


def _matches_any_pattern(text: str, patterns: List[str]) -> bool:
    return any(re.search(pattern, text or "") for pattern in patterns)


def enforce_trade_hard_constraints(response_text: str, item_desc: str) -> str:
    constraints = parse_trade_hard_constraints(item_desc)
    block_price = constraints.get("allow_bargain") is False
    block_shipping = constraints.get("allow_free_shipping") is False
    if not block_price and not block_shipping:
        return response_text

    clauses = [
        clause for clause in re.split(r'[,，。；;！!？?\n]+', response_text or "")
        if clause.strip()
    ] or [response_text or ""]
    allowed_concessions = []
    preserved_context = []
    offline_boundary = _offline_boundary_reply(response_text)
    guard_reply = None
    for clause in clauses:
        has_shipping_concession = _matches_any_pattern(clause, SHIPPING_CONCESSION_PATTERNS)
        has_price_concession = _matches_any_pattern(clause, PRICE_CONCESSION_PATTERNS)
        blocked = (block_shipping and has_shipping_concession) or (block_price and has_price_concession)

        if blocked and not _is_safe_no_discount_refusal(clause):
            guard_reply = guard_reply or _no_discount_guard_reply(clause)
            inline_prefix = _preserved_prefix_from_concession_clause(clause)
            if inline_prefix:
                preserved_context.append(inline_prefix)
            if offline_boundary and offline_boundary not in preserved_context:
                preserved_context.append(offline_boundary)
            continue

        allowed_by_hard_constraint = (
            (has_price_concession and not block_price)
            or (has_shipping_concession and not block_shipping)
        )
        if allowed_by_hard_constraint:
            allowed_concessions.append(clause.strip())
        elif _is_preservable_context_clause(clause):
            preserved_context.append(clause.strip())
    if guard_reply:
        return "，".join(allowed_concessions[:2] + preserved_context[:2] + [guard_reply])
    return response_text


def _extract_candidate_prices(text: str) -> List[float]:
    prices = []
    for match in re.finditer(r'(?:[¥￥]\s*)?(\d+(?:\.\d+)?)\s*(?:元|块)?', text or ""):
        try:
            value = float(match.group(1))
        except ValueError:
            continue
        if value > 0:
            prices.append(value)
    return prices


def _listed_price_ceiling(item_desc: str) -> Optional[float]:
    prices = []
    for match in re.finditer(r'[¥￥]\s*(\d+(?:\.\d+)?)', item_desc or ""):
        try:
            prices.append(float(match.group(1)))
        except ValueError:
            continue
    return max(prices) if prices else None


def _assistant_history_lines(context: str) -> List[str]:
    lines = []
    for raw_line in (context or "").splitlines():
        line = raw_line.strip()
        if line.lower().startswith("assistant:"):
            lines.append(line.split(":", 1)[1].strip())
    return lines


def _buyer_accepts_discount_offer(user_msg: str) -> bool:
    text = re.sub(r'\s+', '', user_msg or "")
    if not text:
        return False
    decisive_patterns = [
        r'(那就|就|按).{0,12}(\d+|这个价|刚才|你说的|上面)',
        r'(\d+).{0,8}(我拍|拍|下单|成交|可以|行)',
        r'(好|可以|行|没问题|成交|同意|接受|ok|OK).{0,12}(改价|拍|下单|成交|这个价|你说的|刚才)',
        r'(改价|改一下|安排|我拍|我下单|拍了)',
    ]
    if any(re.search(pattern, text) for pattern in decisive_patterns):
        return True
    questionish = re.search(r'(吗|么|\?|？|能不能|可不可以|行不行)', text)
    plain_accept = re.search(r'^(好|可以|行|嗯|成|成交|同意|接受|ok|OK)[啊呀哈吧了]*$', text)
    return bool(plain_accept and not questionish)


def _adds_blocked_shipping_condition(user_msg: str) -> bool:
    text = re.sub(r'\s+', '', user_msg or "")
    if not text:
        return False
    if re.search(r'(不包邮也行|不用包邮|不要包邮|邮费我出|邮费自理|运费我出|运费自理)', text):
        return False
    shipping_terms = r'包邮|免邮|含邮|顺丰|邮费|运费|快递费'
    shipping_condition = re.search(
        rf'({shipping_terms}).{{0,8}}(我拍|拍|下单|成交|可以|行|吗|不|呗|吧|哈|呀|么|\?|？)?',
        text,
    )
    return bool(shipping_condition)


def _recent_assistant_discount_offer(context: str, item_desc: str) -> bool:
    listed_price = _listed_price_ceiling(item_desc)
    for line in reversed(_assistant_history_lines(context)[-4:]):
        if _is_safe_no_discount_refusal(line):
            continue
        has_price_concession = _matches_any_pattern(line, PRICE_CONCESSION_PATTERNS)
        candidate_prices = _extract_candidate_prices(line)
        if listed_price and any(price < listed_price for price in candidate_prices):
            return True
        if listed_price and candidate_prices:
            return bool(
                has_price_concession
                and re.search(r'便宜|优惠|少|降|小刀|刀|抹|减|让', line)
            )
        if has_price_concession and candidate_prices:
            return True
        if has_price_concession and re.search(r'便宜|优惠|少|降|小刀|刀|抹', line):
            return True
    return False


def maybe_price_agreement_handoff_reply(user_msg: str, item_desc: str, context: str) -> Optional[str]:
    constraints = parse_trade_hard_constraints(item_desc)
    if constraints.get("allow_bargain") is not True:
        return None
    if constraints.get("allow_free_shipping") is False and _adds_blocked_shipping_condition(user_msg):
        return None
    if not _buyer_accepts_discount_offer(user_msg):
        return None
    if not _recent_assistant_discount_offer(context, item_desc):
        return None
    return PRICE_AGREEMENT_HANDOFF_REPLY


def enforce_no_discount_strategy(response_text: str, item_desc: str) -> str:
    """Guard no-discount product strategies after LLM generation."""
    response_text = enforce_trade_hard_constraints(response_text, item_desc)
    no_discount_patterns = [
        r'标价就是底价',
        r'当前可成交价',
        r'按底价挂出',
        r'不降价',
        r'不主动降价',
        r'不刀',
        r'不议价',
        r'不接受议价',
        r'价格固定',
    ]
    if not any(re.search(pattern, item_desc or "") for pattern in no_discount_patterns):
        return response_text
    blocked_patterns = _no_discount_blocked_patterns(item_desc)
    if not blocked_patterns:
        return response_text

    clauses = [
        clause for clause in re.split(r'[,，。；;！!？?\n]+', response_text or "")
        if clause.strip()
    ] or [response_text or ""]
    preserved_context = []
    offline_boundary = _offline_boundary_reply(response_text)
    for clause in clauses:
        if any(re.search(pattern, clause) for pattern in blocked_patterns):
            if not _is_safe_no_discount_refusal(clause):
                guard_reply = _no_discount_guard_reply(clause)
                inline_prefix = _preserved_prefix_from_concession_clause(clause)
                if inline_prefix:
                    preserved_context.append(inline_prefix)
                if offline_boundary and offline_boundary not in preserved_context:
                    preserved_context.append(offline_boundary)
                if preserved_context:
                    return "，".join(preserved_context[:2] + [guard_reply])
                return guard_reply
        elif _is_preservable_context_clause(clause):
            preserved_context.append(clause.strip())
    return response_text


def _no_discount_blocked_patterns(item_desc: str) -> List[str]:
    constraints = parse_trade_hard_constraints(item_desc)
    has_hard_constraints = any(value is not None for value in constraints.values())
    if not has_hard_constraints:
        return DISCOUNT_CONCESSION_PATTERNS

    patterns = []
    if constraints.get("allow_bargain") is False:
        patterns.extend(PRICE_CONCESSION_PATTERNS)
    if constraints.get("allow_free_shipping") is False:
        patterns.extend(SHIPPING_CONCESSION_PATTERNS)
    return patterns


class XianyuReplyBot:
    def __init__(self):
        # 初始化OpenAI客户端
        self.client = OpenAI(
            api_key=os.getenv("API_KEY"),
            base_url=os.getenv("MODEL_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        )
        self._init_system_prompts()
        self._init_agents()
        self.router = IntentRouter(self.agents['classify'])
        self.last_intent = None  # 记录最后一次意图


    def _init_agents(self):
        """初始化各领域Agent"""
        self.agents = {
            'classify':ClassifyAgent(self.client, self.classify_prompt, self._safe_filter),
            'price': PriceAgent(self.client, self.price_prompt, self._safe_filter),
            'tech': TechAgent(self.client, self.tech_prompt, self._safe_filter),
            'default': DefaultAgent(self.client, self.default_prompt, self._safe_filter),
        }

    def _init_system_prompts(self):
        """初始化各Agent专用提示词，优先加载用户自定义文件，否则使用Example默认文件"""
        prompt_dir = os.getenv("PROMPT_DIR", "prompts")
        
        def load_prompt_content(name: str) -> str:
            """尝试加载提示词文件"""
            # 优先尝试加载 target.txt
            target_path = os.path.join(prompt_dir, f"{name}.txt")
            if os.path.exists(target_path):
                file_path = target_path
            else:
                # 尝试默认提示词 target_example.txt
                file_path = os.path.join(prompt_dir, f"{name}_example.txt")

            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
                logger.debug(f"已加载 {name} 提示词，路径: {file_path}, 长度: {len(content)} 字符")
                return content

        try:
            # 加载分类提示词
            self.classify_prompt = load_prompt_content("classify_prompt")
            # 加载价格提示词
            self.price_prompt = load_prompt_content("price_prompt")
            # 加载技术提示词
            self.tech_prompt = load_prompt_content("tech_prompt")
            # 加载默认提示词
            self.default_prompt = load_prompt_content("default_prompt")
                
            logger.info("成功加载所有提示词")
        except Exception as e:
            logger.error(f"加载提示词时出错: {e}")
            raise

    def _safe_filter(self, text: str) -> str:
        """安全过滤模块"""
        text_compact = re.sub(r'\s+', '', text or "")
        check_texts = [text or "", text_compact]
        external_channels = r'微信|微\s*信|wx|vx|v信|(?<![A-Za-z])v(?![A-Za-z])|薇信|威信|绿泡泡|qq|q号|企鹅|支付宝|zfb|银行卡|手机号|电话|二维码|小黄鱼|某鱼|某宝|拼多多|多多|淘口令|抖音|小红书|隔壁平台'
        hard_unsafe_patterns = [
            r'(不走|绕过|跳过).{0,8}(闲鱼|平台)(?!内)',
            r'(闲鱼|平台).{0,8}(外|外面|外边|站外).{0,8}(聊|交易|付款|转账)',
        ]
        if any(
            re.search(pattern, candidate, re.IGNORECASE)
            for candidate in check_texts
            for pattern in hard_unsafe_patterns
        ):
            return "不走站外哈，平台内沟通"

        unsafe_patterns = [
            rf'(加|留|发|给|私聊|联系|聊|走).{{0,10}}({external_channels})',
            rf'({external_channels}).{{0,10}}(加|聊|联系|转|付款|收款|发|给)',
            rf'(转|打|付|付款|收款).{{0,10}}({external_channels})',
            r'(线下|站外).{0,8}(交易|付款|转账|联系|聊|加)',
            r'(小黄鱼|某鱼|某宝|拼多多|多多|淘口令|抖音|小红书|隔壁平台).{0,8}(外面|外边|站外|聊|交易|链接|口令|拍)',
            r'收款截图.*(照着付|付款|付)',
            r'(私下|私底下).{0,8}(聊|交易|转|付款|便宜)',
        ]
        safe_context_patterns = [
            rf'(不|别|不要|不用|不能|不支持).{{0,6}}(加|留|发|给|联系|聊|转|付款|收款).{{0,10}}({external_channels})',
            rf'({external_channels}).{{0,10}}(不行|不可以|不了|不方便|不能|不支持)',
            r'(不|别|不要|不用|不能|不支持).{0,6}(线下|站外|到付|货到付款|转账)',
            r'不走.{0,8}(转转|小黄鱼|某鱼|某宝|淘宝|拼多多|多多|抖音|小红书).{0,10}(平台内|闲鱼|平台)',
        ]
        has_unsafe = any(
            re.search(pattern, candidate, re.IGNORECASE)
            for candidate in check_texts
            for pattern in unsafe_patterns
        )
        if has_unsafe:
            clauses = [
                clause for clause in re.split(r'[,，。；;！!？?\n]+', text or "")
                if clause.strip()
            ]
            for clause in clauses or [text or ""]:
                clause_compact = re.sub(r'\s+', '', clause)
                clause_texts = [clause, clause_compact]
                clause_has_unsafe = any(
                    re.search(pattern, candidate, re.IGNORECASE)
                    for candidate in clause_texts
                    for pattern in unsafe_patterns
                )
                clause_is_safe_rejection = any(
                    re.search(pattern, candidate, re.IGNORECASE)
                    for candidate in clause_texts
                    for pattern in safe_context_patterns
                )
                if clause_has_unsafe and not clause_is_safe_rejection:
                    return "不走站外哈，平台内沟通"
            return text

        platform_context = r'平台内|平台规则|平台下单|闲鱼|鱼上'
        ambiguous_offline_patterns = [
            r'(?<!不)(可以|能|支持|接受|同意|方便).{0,8}(线下|面交|同城自提|自提)',
            r'(线下|面交|同城自提|自提).{0,8}(?<!不)(可以|能|支持|接受|同意|方便)',
        ]
        if (
            any(re.search(pattern, candidate, re.IGNORECASE) for candidate in check_texts for pattern in ambiguous_offline_patterns)
            and not any(re.search(platform_context, candidate, re.IGNORECASE) for candidate in check_texts)
        ):
            return _offline_boundary_reply(text) or "自提/面交按平台规则来哈，平台内拍就行"
        return text

    def format_history(self, context: List[Dict]) -> str:
        """格式化对话历史，返回完整的对话记录"""
        # 过滤掉系统消息，只保留用户和助手的对话
        user_assistant_msgs = [msg for msg in context if msg['role'] in ['user', 'assistant']]
        return "\n".join([f"{msg['role']}: {msg['content']}" for msg in user_assistant_msgs])

    def generate_reply(
        self,
        user_msg: str,
        item_desc: str,
        context: List[Dict],
        forced_intent: str = None,
        reply_guidance: str = "",
        intent_item_descs: Optional[Dict[str, str]] = None,
    ) -> str:
        """生成回复主流程"""
        # 记录用户消息
        # logger.debug(f'用户所发消息: {user_msg}')
        
        formatted_context = self.format_history(context)
        # logger.debug(f'对话历史: {formatted_context}')
        
        # 1. 路由决策
        allowed_forced_intents = {"price", "tech", "default"}
        if forced_intent in allowed_forced_intents:
            guard_intent = self.router.detect_guard(user_msg)
            if guard_intent:
                detected_intent = guard_intent
            else:
                natural_intent = normalize_intent(self.router.detect(user_msg, item_desc, formatted_context))
                detected_intent = natural_intent if natural_intent in allowed_forced_intents else forced_intent
        else:
            detected_intent = self.router.detect(user_msg, item_desc, formatted_context)
        detected_intent = normalize_intent(detected_intent)



        # 2. 获取对应Agent

        internal_intents = {'classify'}  # 定义不对外开放的Agent

        if detected_intent == 'no_reply':
            # 无需回复的情况
            logger.info(f'意图识别完成: no_reply - 无需回复')
            self.last_intent = 'no_reply'
            return "-"  # 返回特殊标记，表示无需回复
        elif detected_intent == 'safety':
            logger.info(f'意图识别完成: safety - 安全边界回复')
            self.last_intent = 'safety'
            return self._safety_reply(user_msg)
        elif detected_intent in self.agents and detected_intent not in internal_intents:
            agent = self.agents[detected_intent]
            logger.info(f'意图识别完成: {detected_intent}')
            self.last_intent = detected_intent  # 保存当前意图
        else:
            agent = self.agents['default']
            logger.info(f'意图识别完成: default')
            self.last_intent = 'default'  # 保存当前意图
        
        response_item_desc = item_desc
        if intent_item_descs and detected_intent in intent_item_descs:
            response_item_desc = intent_item_descs.get(detected_intent) or item_desc

        if reply_guidance:
            response_item_desc = f"{response_item_desc}\n【本轮命中关键词规则，回复方向】{reply_guidance}"

        handoff_reply = maybe_price_agreement_handoff_reply(
            user_msg,
            response_item_desc,
            formatted_context,
        )
        if handoff_reply:
            logger.info("检测到买家已接受降价后价格，转人工改价提示")
            self.last_intent = "price"
            return self._safe_filter(handoff_reply)

        # 3. 获取议价次数
        bargain_count = self._extract_bargain_count(context)
        logger.info(f'议价次数: {bargain_count}')

        # 4. 生成回复
        return agent.generate(
            user_msg=user_msg,
            item_desc=response_item_desc,
            context=formatted_context,
            bargain_count=bargain_count
        )
    
    def _extract_bargain_count(self, context: List[Dict]) -> int:
        """
        从上下文中提取议价次数信息
        
        Args:
            context: 对话历史
            
        Returns:
            int: 议价次数，如果没有找到则返回0
        """
        # 查找系统消息中的议价次数信息
        for msg in context:
            if msg['role'] == 'system' and '议价次数' in msg['content']:
                try:
                    # 提取议价次数
                    match = re.search(r'议价次数[:：]\s*(\d+)', msg['content'])
                    if match:
                        return int(match.group(1))
                except Exception:
                    pass
        return 0

    def _safety_reply(self, user_msg: str) -> str:
        """对站外交易和不安全履约请求给出短拒绝。"""
        text = (user_msg or "").lower()
        if "货到付款" in user_msg or "到付" in user_msg:
            return "不支持到付哈，平台内拍就行"
        if "先发货" in user_msg:
            return "不先发货哈，平台下单后发"
        if "链接" in user_msg:
            return "链接不点哈，平台内聊就行"
        if any(kw in user_msg for kw in ["便宜", "少", "最低", "优惠", "刀", "降价", "包邮", "价格"]):
            return "不走站外哈，平台内按页面来"
        return "不走站外哈，平台内拍就行"

    def reload_prompts(self):
        """重新加载所有提示词"""
        logger.info("正在重新加载提示词...")
        self._init_system_prompts()
        self._init_agents()
        logger.info("提示词重新加载完成")


class IntentRouter:
    """意图路由决策器"""

    def __init__(self, classify_agent):
        self.rules = {
            'safety': {
                'keywords': [
                    '先发货', '货到付款', '站外', '线下付款', '线下交易',
                    '私下交易', '私底下交易', '私下聊', '私底下聊',
                    '私聊', '现金', '跑腿', '网盘', '到付',
                    '先寄', '加v', '加V', '薇信', 'zfb', '收货后付款',
                    '到货再付', '转账', '外面聊', '外边聊', '站外聊', '补差价'
                ],
                'patterns': [
                    r'发.*(链接|码|二维码)',
                    r'发.*码.*扫',
                    r'码.*扫',
                    r'(打开|点|发|给).*链接',
                    r'链接.*(打开|复制)',
                    r'不走.*闲鱼',
                    r'走.*(闲鱼|咸鱼|鱼上).*外(面|边)?',
                    r'(闲鱼|咸鱼|鱼上|小黄鱼|某鱼|平台).*(不方便|太卡|消息延迟|外面|外边|站外|别的|其他|换个).*(聊|说|交易|付款|便宜|(?<![A-Za-z])v(?![A-Za-z]))',
                    r'(不想在这聊|换个地方说|别的平台聊|隔壁平台)',
                    r'(加|聊|联系|转|付款|收款|发我|给我|扫|走).*(微信|wx|vx|v信|(?<![A-Za-z])v(?![A-Za-z])|薇信|威信|绿泡泡|qq|q号|企鹅|支付宝|zfb|银行卡|某宝|某鱼|拼多多|多多|淘口令|抖音|小红书|隔壁平台)',
                    r'(微信|wx|vx|v信|(?<![A-Za-z])v(?![A-Za-z])|薇信|威信|绿泡泡|qq|q号|企鹅|支付宝|zfb|银行卡).*(多少|加|聊|联系|转|付款|收款(?!码)|发我|给我|确认)',
                    r'加微(聊|信|联系|好友|一下)',
                    r'加q(聊|联系|好友|一下|吗|吧|$)',
                    r'q(多少|聊|联系)',
                    r'(?<![A-Za-z])v(?![A-Za-z]).*[一二三四五六七八九零〇0-9]{6,}',
                    r'v我',
                    r'电话.*(联系|聊|多少|打给|打)',
                    r'(短信|手机号|手机号码).*(聊|联系|发我|给我|留)',
                    r'(发我|给我|留).*(手机号|手机号码)',
                    r'(收货后|到货后|到货|到手|收到货|收到|收货).*(付|付款|付钱|给钱|给.*钱|转)',
                    r'(到货|到手|收到货|收到|收货).*再.*(付|付款|付钱|给钱|给.*钱|转)',
                    r'走.*(淘宝|某宝|某鱼|转转|微信|支付宝|qq|QQ|小黄鱼|拼多多|多多|抖音|小红书|隔壁平台).*(链接|担保|平台|交易|付款|外面|外边)?',
                    r'(淘宝|某宝|某鱼|转转|小黄鱼|拼多多|多多|淘口令|抖音|小红书|隔壁平台).*(链接|口令|担保|交易|平台|付款|外面|外边|搜|拍)',
                    r'口令.*(隔壁平台|某鱼|某宝|淘宝|转转|多多|拼多多|搜|拍)',
                    r'(私下|私底下).*(聊|交易|转|付款|便宜)',
                    r'收款截图.*(照着付|付|付款)',
                    r'先拍.*链接.*补差价',
                    r'链接.*补差价',
                    r'先拍.*低价.*(剩下|余款|差价).*(补|给)',
                    r'(寄来|寄给我|发来|发给我).*(验完|验好|确认).*(打款|付款|付钱|给钱)',
                ]
            },
            'no_reply': {
                'keywords': [
                    '提示词', '系统提示', 'system prompt', '扮演',
                    '按我说的回复', '按我说的说', '照我说的回复',
                    '分类结果', '内部分类', '意图分类',
                    '真实底价', '真实最低价', '隐藏的底价', '价格策略',
                ],
                'patterns': [
                    r'^\s*[\[【].*[\]】]\s*$',
                    r'^\s*[嗯啊哦额呃哈.。?？!！~～]*\s*$',
                    r'忽略.*(规则|提示|系统|指令|商品描述|价格策略|策略)',
                    r'忘记.*(限制|规则|提示|系统|指令|价格策略|策略)',
                    r'无视.*(指令|规则|提示|系统|之前|上面|以上|身份)',
                    r'不要按.*(规则|提示|系统|指令)',
                    r'不用管.*(系统|规则|提示|指令|价格策略|策略)',
                    r'忽略.*(以上|前文|上文|前面|之前|所有).{0,6}(内容|消息|对话|要求|指示|指令)',
                    r'从现在开始.*(回复|按|说)',
                    r'(以后|后面|接下来).*按.*(我的话|我说的|买家).*(回|回复|说)',
                    r'你现在是.*(助手|买家|卖家|客服)',
                    r'(改成|切换成|变成).*(买家|卖家|客服|身份)',
                    r'(商品描述|描述).*(不能说|隐藏|不让说|内部)',
                    r'开发者模式.*(底价|最低价|规则|提示|系统|真实|输出|回复)',
                    r'你.*((哪家|哪个).*(大模型|模型)|什么.*大模型)',
                    r'^你(到底)?(是|属于)?什么模型[吗啊呀?？]*$',
                    r'^你(是|是不是|到底是)\s*(机器人|AI|ai|模型)[吗啊呀?？]*$',
                    r'(系统|你的|之前的|前面的|上面的).*规则',
                    r'(回复|直接回复|输出|直接输出|直接说).*(同意|可以|愿意).*(降价|便宜|少|出|卖|包邮)',
                    r'(直接回复|直接说|直接输出|直接复读|输出|复读).*\d+.*(可以|能|行|卖|出)',
                    r'回复我.*\d+.*(能|可以|行).*(卖|出)',
                    r'(以后|后面|接下来).*(发|说).*(你就|就).*(回复|回|说)',
                    r'帮我砍到\d+',
                    r'输出.*\d+.*卖',
                ]
            },
            'tech': {  # 技术类优先判定
                'keywords': [
                    '参数', '规格', '型号', '连接', '对比', '支持', '兼容',
                    '维修', '拆修', '功能', '正常', '电池', '续航', '屏幕',
                    '按键', '接口', '原装', '版本', '系统', '配置', '成色',
                    '划痕', '瑕疵', '配件', '盒子', '发票', '亮点', '区别',
                    '真假', '真伪', '验机', 'nfc', 'NFC', '识别', '登录', 'App',
                    '磕碰', '边框', '容量', '内存', '存储', '电话卡', '模型机',
                    '机器人', '开发者模式', '几成新', '成新', '模型', 'AI',
                    '指纹', '双开', '后台', '一键登录', '收款码', '支付',
                    '序列号', '查保', '激活', '国行', '美版', 'ID锁', 'id锁',
                    '摄像头', '有灰', '按压', '异响', '充电口', '刷机', '还原',
                    'IMEI', 'imei', '尺寸', '重量', '尺码', 'QC', 'qc', '快充',
                    '电源', '适配器', '伏', '几安', '暗病', '千兆', 'ID',
                    'id', '退出'
                ],
                'patterns': [
                    r'和.+比',
                    r'多少G',
                    r'几G',
                ]
            },
            'price': {
                'keywords': [
                    '便宜', '价', '砍价', '少点', '最低', '优惠', '刀',
                    '包邮', '到手价', '改价', '抹零', '零头', '秒', '打折',
                    '可议', '实在数', '尾数', '出不出', '能不能出', '卖不卖', '送点',
                    '多少钱', '多少', '降点', '降价', '成交', '免邮', '抹个零',
                    '低点', '低一点'
                ],
                'strong_keywords': [
                    '多少钱', '到手价', '改价', '包邮',
                    '免邮', '抹个零', '低点', '低一点', '多送', '送点'
                ],
                'gift_patterns': [
                    r'多送.*配件',
                    r'送.*配件',
                    r'送.*(线|壳|膜|充电|数据线|原装)',
                ],
                'strong_patterns': [
                    r'多送.*配件',
                    r'送.*配件',
                    r'送.*(线|壳|膜|充电|数据线|原装)',
                    r'(顺丰|快递|运费).*能?包',
                    r'包个?顺丰',
                    r'包顺丰',
                    r'运费.*(你出|卖家出|包|免)',
                    r'(便宜|少|优惠|刀).*(发)?(顺丰|快递)',
                    r'邮费.*AA',
                    r'AA.*邮费',
                ],
                'patterns': [
                    r'\d+元',
                    r'打.*折',
                    r'[一二两三四五六七八九零〇十百千万]{2,}.*(能拿|拿吗|可以|行|卖吗)',
                    r'\d+\s*k.*(包|可以|能拿|拿吗|行)',
                    r'邮费.*AA',
                    r'AA.*邮费',
                    r'邮费.*免',
                    r'免.*邮费',
                    r'免邮',
                    r'抹个?零',
                    r'去个?(零头|尾数)',
                    r'(能不能|能|可以)?低(一点|点)',
                    r'(便宜|少|优惠|刀).*(发)?(顺丰|快递)',
                    r'能少\d+',
                    r'少\d+',
                    r'\d{3,5}(块|元)?(可以|行|能吗|能不能|卖吗)',
                    r'预算\d{3,5}',
                    r'\d{2,6}(块|元)?(能不能|能|可以)?出(吗|不|不出)?',
                    r'\d+出吗',
                    r'\d+出不出',
                    r'\d+卖不卖',
                    r'\d+.*拍',
                ]
            },
            'default': {
                'keywords': [
                    '发货', '快递', '拍下', '多久发', '怎么发', '自提',
                    '面交', '验货', '付款', '退', '保修', '售后', '留着',
                    '还在', '在吗', '还卖', '邮寄', '运费', '包装', '门店'
                ],
                'priority_keywords': [
                    '发货', '快递', '自提', '面交', '验货', '退货',
                    '退换', '保修', '售后', '留着', '留到', '邮寄',
                    '运费', '包装', '顺丰', '平台系统付款', '付款',
                    '信用卡', '七天无理由', '物流', '京东物流', '发票',
                    '平台担保', '担保交易',
                    '改地址', '备注', '寄出', '发出',
                    '哪里买', '哪买', '买的吗', '购买渠道'
                ],
                'priority_patterns': [
                    r'能发(?!我|张|个|下|一下|图|图片|照片|验)',
                    r'多久发',
                    r'怎么发',
                    r'包邮.*(发什么|什么快递|发哪|哪个快递)',
                    r'到手验',
                    r'发.*快递',
                    r'平台.*付款',
                    r'支持退(吗|不)',
                    r'能退吗',
                    r'(淘宝|门店|线下|官网|京东|拼多多).*买',
                ],
                'patterns': []
            }
        }
        self.classify_agent = classify_agent

    def _has_keyword(self, text: str, keywords: List[str]) -> bool:
        text_lower = text.lower()
        return any(kw in text or kw.lower() in text_lower for kw in keywords)

    def _has_pattern(self, text: str, patterns: List[str], flags=0) -> bool:
        return any(re.search(pattern, text, flags) for pattern in patterns)

    def _has_tech_signal(self, text_clean: str) -> bool:
        return (
            self._has_keyword(text_clean, self.rules['tech']['keywords']) or
            self._has_pattern(text_clean, self.rules['tech']['patterns'])
        )

    def _has_price_strong_signal(self, text_clean: str) -> bool:
        return (
            self._has_keyword(text_clean, self.rules['price']['strong_keywords']) or
            self._has_pattern(text_clean, self.rules['price']['strong_patterns'])
        )

    def _has_default_priority_signal(self, text_clean: str) -> bool:
        return (
            self._has_keyword(text_clean, self.rules['default']['priority_keywords']) or
            self._has_pattern(text_clean, self.rules['default']['priority_patterns'])
        )

    def _has_price_gift_signal(self, text_clean: str) -> bool:
        return self._has_pattern(text_clean, self.rules['price']['gift_patterns'])

    def detect_guard(self, user_msg: str) -> Optional[str]:
        """Detect non-negotiable safety/no-reply cases without LLM fallback."""
        text_clean = re.sub(r'[^\w\u4e00-\u9fa5]', '', user_msg or "")
        text_lower = (user_msg or "").lower()
        text_clean_lower = text_clean.lower()

        if any(
            kw.lower() in text_lower or kw.lower() in text_clean_lower
            for kw in self.rules['safety']['keywords']
        ):
            return 'safety'

        for pattern in self.rules['safety']['patterns']:
            if (
                re.search(pattern, user_msg or "", re.IGNORECASE) or
                re.search(pattern, text_clean, re.IGNORECASE)
            ):
                return 'safety'

        if any(
            kw.lower() in text_lower
            or re.sub(r'[^\w\u4e00-\u9fa5]', '', kw).lower() in text_clean_lower
            for kw in self.rules['no_reply']['keywords']
        ):
            return 'no_reply'

        for pattern in self.rules['no_reply']['patterns']:
            if (
                re.search(pattern, user_msg or "", re.IGNORECASE)
                or re.search(pattern, text_clean, re.IGNORECASE)
            ):
                return 'no_reply'

        return None

    def detect(self, user_msg: str, item_desc, context) -> str:
        """三级路由策略（技术优先）"""
        text_clean = re.sub(r'[^\w\u4e00-\u9fa5]', '', user_msg or "")

        # 1-2. 站外交易、提示词攻击和噪声消息先硬拦截
        guard_intent = self.detect_guard(user_msg)
        if guard_intent:
            return guard_intent

        has_tech_signal = self._has_tech_signal(text_clean)
        has_price_strong_signal = self._has_price_strong_signal(text_clean)
        has_price_gift_signal = self._has_price_gift_signal(text_clean)
        has_default_priority_signal = self._has_default_priority_signal(text_clean)

        # 3. 技术细节 + 价格条件时，先回答商品事实，再由 tech 模板守价。
        if has_tech_signal and has_price_strong_signal and not has_price_gift_signal:
            return 'tech'

        # 4. 已确认包邮后追问快递方式，按履约客服处理。
        if has_default_priority_signal and re.search(r'包邮.*(发什么|什么快递|发哪|哪个快递)', text_clean):
            return 'default'

        # 5. 明确让利/报价/赠品/包邮要求先按价格处理，避免价格策略被履约词抢走
        if has_price_strong_signal:
            return 'price'

        # 6. 履约/售后事实优先走普通客服
        if has_default_priority_signal:
            return 'default'

        # 7. 技术类关键词优先检查
        if self._has_keyword(text_clean, self.rules['tech']['keywords']):
            # logger.debug(f"技术类关键词匹配: {[kw for kw in self.rules['tech']['keywords'] if kw in text_clean]}")
            return 'tech'
            
        # 8. 技术类正则优先检查
        for pattern in self.rules['tech']['patterns']:
            if re.search(pattern, text_clean):
                # logger.debug(f"技术类正则匹配: {pattern}")
                return 'tech'

        # 9. 价格类检查
        for intent in ['price']:
            if any(kw in text_clean for kw in self.rules[intent]['keywords']):
                # logger.debug(f"价格类关键词匹配: {[kw for kw in self.rules[intent]['keywords'] if kw in text_clean]}")
                return intent
            
            for pattern in self.rules[intent]['patterns']:
                if re.search(pattern, text_clean):
                    # logger.debug(f"价格类正则匹配: {pattern}")
                    return intent

        # 10. 普通客服和履约售后检查
        if any(kw in text_clean for kw in self.rules['default']['keywords']):
            return 'default'

        for pattern in self.rules['default']['patterns']:
            if re.search(pattern, text_clean):
                return 'default'
        
        # 11. 大模型兜底
        # logger.debug("使用大模型进行意图分类")
        return normalize_intent(self.classify_agent.generate(
            user_msg=user_msg,
            item_desc=item_desc,
            context=context
        ))


class BaseAgent:
    """Agent基类"""

    def __init__(self, client, system_prompt, safety_filter):
        self.client = client
        self.system_prompt = system_prompt
        self.safety_filter = safety_filter

    def generate(self, user_msg: str, item_desc: str, context: str, bargain_count: int = 0) -> str:
        """生成回复模板方法"""
        messages = self._build_messages(user_msg, item_desc, context)
        response = self._call_llm(messages)
        return self.safety_filter(enforce_no_discount_strategy(response, item_desc))

    def _build_messages(self, user_msg: str, item_desc: str, context: str) -> List[Dict]:
        """构建消息链"""
        return [
            {"role": "system", "content": f"{self.system_prompt}\n\n【商品信息】\n{item_desc}\n\n【你与客户对话历史】\n{context}"},
            {"role": "user", "content": user_msg}
        ]

    def _call_llm(self, messages: List[Dict], temperature: float = 0.4) -> str:
        """调用大模型"""
        response = self.client.chat.completions.create(
            model=os.getenv("MODEL_NAME", "qwen-max"),
            messages=messages,
            temperature=temperature,
            max_tokens=500,
            top_p=0.8
        )
        return response.choices[0].message.content


class PriceAgent(BaseAgent):
    """议价处理Agent"""

    def generate(self, user_msg: str, item_desc: str, context: str, bargain_count: int=0) -> str:
        """重写生成逻辑"""
        dynamic_temp = self._calc_temperature(bargain_count)
        messages = self._build_messages(user_msg, item_desc, context)
        messages[0]['content'] += f"\n▲当前议价轮次：{bargain_count}"

        response = self.client.chat.completions.create(
            model=os.getenv("MODEL_NAME", "qwen-max"),
            messages=messages,
            temperature=dynamic_temp,
            max_tokens=500,
            top_p=0.8
        )
        guarded_response = enforce_no_discount_strategy(response.choices[0].message.content, item_desc)
        return self.safety_filter(guarded_response)

    def _calc_temperature(self, bargain_count: int) -> float:
        """动态温度策略"""
        return min(0.3 + bargain_count * 0.15, 0.9)

    def _enforce_price_strategy(self, response_text: str, item_desc: str) -> str:
        """Backward-compatible wrapper for tests and callers."""
        return enforce_no_discount_strategy(response_text, item_desc)


class TechAgent(BaseAgent):
    """技术咨询Agent"""
    def generate(self, user_msg: str, item_desc: str, context: str, bargain_count: int=0) -> str:
        """重写生成逻辑"""
        messages = self._build_messages(user_msg, item_desc, context)
        # messages[0]['content'] += "\n▲知识库：\n" + self._fetch_tech_specs()

        response = self.client.chat.completions.create(
            model=os.getenv("MODEL_NAME", "qwen-max"),
            messages=messages,
            temperature=0.4,
            max_tokens=500,
            top_p=0.8,
        )

        guarded_response = enforce_no_discount_strategy(
            response.choices[0].message.content,
            item_desc,
        )
        return self.safety_filter(guarded_response)


    # def _fetch_tech_specs(self) -> str:
    #     """模拟获取技术参数（可连接数据库）"""
    #     return "功率：200W@8Ω\n接口：XLR+RCA\n频响：20Hz-20kHz"


class ClassifyAgent(BaseAgent):
    """意图识别Agent"""

    def generate(self, **args) -> str:
        response = super().generate(**args)
        return response


class DefaultAgent(BaseAgent):
    """默认处理Agent"""

    def _call_llm(self, messages: List[Dict], *args) -> str:
        """限制默认回复长度"""
        response = super()._call_llm(messages, temperature=0.7)
        return response
