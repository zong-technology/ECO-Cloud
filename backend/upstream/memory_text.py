"""从 ECO eco/memory.py 提取的无存储依赖文本规则。参见 manifests/upstream.json。"""
import re
import unicodedata

SENSITIVITY = re.compile(
    r"密码|口令|密钥|身份证|银行卡|病历|住址|手机号|验证码|"
    r"password|passcode|api[_ -]?key|secret|sk-[a-z0-9]|token\s*[:=]|"
    r"\b\d{7,}\b|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I,
)
DIRECT = re.compile(r"^(?:请?记住|帮我记住|remember(?: that)?\b)\s*[:：，,]?\s*(.+)$", re.I)
PREFERENCE = re.compile(r"^(?:我(?:更|最)?(?:喜欢|偏好|不喜欢)|i (?:prefer|like|dislike)\b)", re.I)
FACT = re.compile(r"^(?:我的.{1,18}?[是为：:]|my .{1,30}? is\b)", re.I)
SUBJECT = re.compile(
    r"^(?:我的(?P<zh>.{1,18}?)[是为：:]|my (?P<en>.{1,30}?) is\b)", re.I,
)
ENGLISH_STOP_WORDS = {
    "am", "and", "are", "can", "could", "do", "does", "favorite", "for", "from", "have",
    "help", "how", "is", "it", "like", "me", "my", "of", "please", "remember", "that",
    "the", "this", "to", "what", "when", "where", "which", "with", "would", "you", "your",
}
HAN_STOP_BIGRAMS = {
    "一下", "什么", "你们", "你的", "你能", "关于", "可以", "喜欢", "如何", "帮我", "怎么",
    "我喜", "我想", "我的", "我该", "有没", "请问",
}


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).strip("。.!！？?；;")


def terms(text):
    text = normalized(text)
    words = set(re.findall(r"[a-z0-9]{2,}", text)) - ENGLISH_STOP_WORDS
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        for index in range(len(segment) - 1):
            bigram = segment[index:index + 2]
            if bigram in HAN_STOP_BIGRAMS:
                continue
            words.add(bigram)
            if index + 2 < len(segment) and segment[index + 1:index + 3] not in HAN_STOP_BIGRAMS:
                words.add(segment[index:index + 3])
    return words


