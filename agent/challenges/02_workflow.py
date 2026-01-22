# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "openai",
#     "python-dotenv"
# ]
# ///

import os
import json
import sys
import time
from openai import OpenAI
from dotenv import load_dotenv
import re
load_dotenv()

# ==========================================
# 配置区域
# ==========================================
API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
# 允许从环境变量覆盖模型名称，默认为 deepseek-chat
MODEL_NAME = os.getenv("DEEPSEEK_MODEL_NAME", "deepseek-chat")

if not API_KEY:
    print("❌ Error: 请设置环境变量 DEEPSEEK_API_KEY")
    sys.exit(1)

client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

class LongArticleAgent:
    def __init__(self, topic):
        self.topic = topic
        self.outline = []
        self.articles = []
        self.max_context_length = 1000  # 控制上下文长度，防止Token溢出
        self.max_retries = 3  # 设置最大重试次数

    def step1_generate_outline(self):
        """Step 1: 生成章节大纲"""
        print(f"📋 正在规划主题: {self.topic}...")
        
        # 编写 Prompt 让模型生成纯 JSON 列表
        prompt = f"""请为主题《{self.topic}》生成一个详细的章节大纲，包含3个章节，每个章节标题简洁明确，能够全面覆盖主题。

        请严格按照以下JSON格式返回，不要添加其他内容：
        [
        "第一章标题",
        "第二章标题",
        "第三章标题",
        ...
        ]"""

        retry_count = 0
        while retry_count < self.max_retries:
            try:
                response = client.chat.completions.create(
                    model=MODEL_NAME,  # 使用配置的模型名
                    messages=[
                        {"role": "system", "content": "你是一个专业的写作规划师，只输出 JSON Array，不要输出其他任何内容。"},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.7
                )
                content = response.choices[0].message.content
                
                # 容错处理：DeepSeek 偶尔会返回 Markdown 代码块
                if content.startswith("```"):
                    content = content.replace("```json", "").replace("```", "").strip()
                
                # 尝试移除可能的非JSON内容
                content = self._extract_json_from_text(content)
                
                data = json.loads(content)
                
                # 确保返回的是列表
                if isinstance(data, list) and len(data) > 0:
                    self.outline = data
                elif isinstance(data, dict):
                    # 尝试从字典中获取列表
                    if "outline" in data:
                        self.outline = data["outline"]
                    elif "chapters" in data:
                        self.outline = data["chapters"]
                    else:
                        # 如果字典中只有一个数组类型的值，就使用它
                        for key, value in data.items():
                            if isinstance(value, list):
                                self.outline = value
                                break
                
                if not self.outline:
                    raise ValueError("未找到有效的大纲列表")

                print(f"✅ 大纲已生成: {self.outline}")
                return  # 成功生成大纲，退出循环

            except Exception as e:
                retry_count += 1
                print(f"❌ 大纲生成失败 (尝试 {retry_count}/{self.max_retries}): {e}")
                if retry_count < self.max_retries:
                    print("🔄 正在重试...")
                    time.sleep(2)  # 等待2秒后重试
                else:
                    print(f"❌ 经过 {self.max_retries} 次尝试后仍然失败")
                    sys.exit(1)

    def _extract_json_from_text(self, text):
        """从文本中提取JSON部分"""
        # 查找第一个 { 和最后一个 }
        start_idx = text.find('{')
        end_idx = text.rfind('}')
        
        if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
            return text[start_idx:end_idx+1]
        return text

    def step2_generate_content_loop(self):
        """Step 2: 循环生成内容，并维护 Context"""
        if not self.outline:
            print("❌ 无法生成内容，因为没有可用的大纲")
            return

        # 初始化上下文摘要
        previous_summary = f"文章主题：{self.topic}。这是文章的开始。"
        
        print("\n🚀 开始撰写正文...")
        for i, chapter in enumerate(self.outline):
            print(f"[{i+1}/{len(self.outline)}] 正在撰写: {chapter}...")
            
            # 构造 Prompt，核心在于 Context 的注入
            prompt = f"""
            你是一位专业作家。请撰写章节："{chapter}"。
            
            【文章主题】：
            {self.topic}
            
            【前情提要】：
            {previous_summary}
            
            要求：
            1. 内容充实，字数约 800-1000 字，提供详细分析和实例
            2. 必须承接【前情提要】的逻辑，不要重复
            3. 保持与整体主题的一致性
            4. 使用清晰的段落结构，使内容易于阅读
            5. 提供具体的例子或数据支撑观点
            """
            
            retry_count = 0
            chapter_generated = False
            
            while retry_count < self.max_retries and not chapter_generated:
                try:
                    response = client.chat.completions.create(
                        model=MODEL_NAME,  # 使用配置的模型名
                        messages=[
                            {"role": "system", "content": "你是一位资深的内容创作者，专注于撰写高质量、连贯性强的文章。请按照要求撰写内容，确保内容与上下文的连贯性。"},
                            {"role": "user", "content": prompt}
                        ],
                        temperature=0.7,
                        max_tokens=2000  # 控制单次生成的长度，避免过长导致的token浪费
                    )
                    content = response.choices[0].message.content
                    self.articles.append(f"## {chapter}\n\n{content}")
                    
                    # 更新 Context (核心考察点): 创建当前章节的摘要，限制长度防止token溢出
                    # 使用更智能的摘要策略：提取关键句子而不是简单的前后截取
                    previous_summary = self._generate_context_summary(content)
                    
                    print(f"✅ 章节 '{chapter}' 生成完成")
                    chapter_generated = True
                    
                except Exception as e:
                    retry_count += 1
                    print(f"⚠️ 章节 {chapter} 生成失败 (尝试 {retry_count}/{self.max_retries}): {e}")
                    if retry_count < self.max_retries:
                        print("🔄 正在重试...")
                        time.sleep(2)
                    else:
                        print(f"⚠️ 章节 {chapter} 经过 {self.max_retries} 次尝试后仍然失败，跳过此章节")
                        # 添加一个占位符，表示该章节生成失败
                        self.articles.append(f"## {chapter}\n\n⚠️ 此章节内容生成失败")
        
        print("\n✅ 所有章节生成完成")

    def _generate_context_summary(self, content):
        """生成内容摘要，用于上下文传递"""
        if len(content) <= self.max_context_length:
            return f"前情提要：{content}"
        
        # 提取段落开头的句子作为摘要
        sentences = re.split(r'[。！？]', content)
        
        # 累积句子直到达到合适的长度
        summary = ""
        for sentence in sentences:
            if len(summary) + len(sentence) > self.max_context_length - 50:
                break
            summary += sentence + '。'
        
        # 如果摘要太短，补充结尾部分内容
        if len(summary) < 100:
            end_part = content[-(self.max_context_length-len(summary)):]
            return f"前情提要：{summary}{end_part}"
        else:
            return f"前情提要：{summary}"

    def save_result(self):
        if not self.articles:
            print("⚠️ 没有生成任何内容")
            return
            
        filename = "final_article.md"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# {self.topic}\n\n")
            f.write("\n\n".join(self.articles))
        print(f"\n🎉 文章已保存至 {filename}")

if __name__ == "__main__":
    print(f"🔌 Endpoint: {BASE_URL}")
    print(f"🧠 Model: {MODEL_NAME}\n")
    
    agent = LongArticleAgent("2025年 DeepSeek 对 AI 行业的影响")
    agent.step1_generate_outline()
    agent.step2_generate_content_loop()
    agent.save_result()