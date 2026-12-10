#!/usr/bin/env python3
"""
Paper summarization with critical evaluation.

Uses AI (Anthropic Claude API) to summarize papers and provide critical analysis.
"""

from dotenv import load_dotenv
load_dotenv()  # Load environment variables from .env

import json
import logging
import os
import requests
from typing import Dict, Optional, List
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)

# Claude API is always available (uses requests)
HAS_CLAUDE = True


def _analysis_config():
    """Best-effort access to [analysis] settings without failing at import."""
    try:
        from settings import get_settings
        return get_settings().analysis
    except Exception:
        return None


@dataclass
class PaperAnalysis:
    """Structured paper analysis result."""
    title: str
    summary: str  # 2-3 sentence summary
    key_findings: List[str]  # 3-5 important results
    limitations: List[str]  # 2-4 limitations
    possible_improvements: List[str]  # 2-3 suggestions
    methodology_quality: str  # "strong", "moderate", "weak"
    evidence_level: str  # GRADE-style: "high", "moderate", "low", "very low"
    confidence_score: float  # 0.0-1.0

    def to_dict(self) -> Dict:
        return asdict(self)


CRITICAL_EVALUATION_PROMPT = """You are an expert scientific reviewer specializing in virology, infectious diseases, and molecular epidemiology.

Analyze the following scientific paper and provide a structured critical evaluation.

PAPER TITLE: {title}

PAPER CONTENT:
{content}

Provide your analysis in the following JSON format (respond ONLY with valid JSON, no markdown):

{{
    "summary": "2-3 sentence concise summary of the paper's main contribution",
    "key_findings": [
        "Finding 1: specific important result with context",
        "Finding 2: another important result",
        "Finding 3: another key result"
    ],
    "limitations": [
        "Limitation 1: specific methodological or conceptual limitation",
        "Limitation 2: another limitation",
        "Limitation 3: another limitation if significant"
    ],
    "possible_improvements": [
        "Improvement 1: specific suggestion for future work",
        "Improvement 2: another suggestion"
    ],
    "methodology_quality": "strong|moderate|weak",
    "evidence_level": "high|moderate|low|very_low",
    "confidence_score": 0.0-1.0
}}

GUIDELINES FOR EVALUATION:

1. **Summary**: Be concise and accurate. Focus on the main contribution.

2. **Key Findings**: Identify 3-5 most important results. Include:
   - Statistical significance where mentioned
   - Sample sizes
   - Effect sizes if available

3. **Limitations**: Apply critical thinking. Consider:
   - Sample size and representativeness
   - Study design (observational vs experimental)
   - Confounders and biases
   - Generalizability
   - Methodological constraints
   - Missing controls or comparisons

4. **Possible Improvements**: Suggest concrete future directions:
   - Additional experiments needed
   - Better controls
   - Larger sample sizes
   - Different methodologies
   - Validation approaches

5. **Methodology Quality**:
   - "strong": Rigorous design, adequate controls, appropriate statistics
   - "moderate": Some weaknesses but conclusions likely valid
   - "weak": Significant methodological issues

6. **Evidence Level** (GRADE-inspired):
   - "high": Randomized trials, large cohort studies with consistent results
   - "moderate": Well-designed observational studies, smaller RCTs
   - "low": Small studies, potential bias, inconsistent results
   - "very_low": Case reports, expert opinion, severe methodological issues

7. **Confidence Score**:
   - How confident are you in the paper's conclusions?
   - Consider: methodology, sample size, effect size, reproducibility

Be objective and rigorous. Do not overstate findings or ignore flaws."""


class ClaudeSummarizer:
    """Summarize using an Anthropic- or OpenAI-compatible chat API."""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None):
        """
        Initialize Claude summarizer.

        Two endpoint styles are supported, selected from the base URL:
          * OpenAI-style: URL ends with /chat/completions (e.g. the HKU gateway).
            Authenticated with an "api-key" header, JSON body, choices[] response.
          * Anthropic-style: everything else (e.g. https://api.anthropic.com).
            POSTs to <base>/v1/messages with an "x-api-key" header.

        Args:
            api_key: API key. If None, looks for ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY env var.
            base_url: API base URL. If None, looks for ANTHROPIC_BASE_URL env var or uses default.
            model: Model name; defaults to [analysis].model in config.toml.
        """
        self.api_key = api_key or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError("API key required. Set ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY in .env.")

        config = _analysis_config()
        self.base_url = (base_url or os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")
        self.model = model or (config.model if config else "glm-4.7")
        self.max_tokens = config.max_tokens if config else 2000
        self.timeout = config.timeout if config else 120.0
        self.mode = "openai" if self.base_url.endswith("/chat/completions") else "anthropic"
        # Populated on failure so callers can show why summarization was skipped.
        self.last_error: Optional[str] = None

    def analyze_paper(self, title: str, content: str,
                      max_content_length: Optional[int] = None) -> Optional[PaperAnalysis]:
        """
        Analyze a paper using Claude API.

        Args:
            title: Paper title
            content: Paper content (abstract + body)
            max_content_length: Maximum content to send to API

        Returns:
            PaperAnalysis object or None on error
        """
        config = _analysis_config()
        if max_content_length is None:
            max_content_length = config.max_content_chars if config else 30000

        # Truncate content if too long
        if len(content) > max_content_length:
            content = content[:max_content_length]
            logger.warning(f"Content truncated to {max_content_length} chars")

        prompt = CRITICAL_EVALUATION_PROMPT.format(
            title=title,
            content=content
        )

        self.last_error = None

        try:
            result_text = self._call_model(prompt).strip()

            # Parse JSON response
            # Handle potential markdown code blocks
            if result_text.startswith("```"):
                lines = result_text.split("\n")
                # Remove first and last line if they're code block markers
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].strip() == "```":
                    lines = lines[:-1]
                result_text = "\n".join(lines)

            parsed = json.loads(result_text)

            return PaperAnalysis(
                title=title,
                summary=parsed.get("summary", ""),
                key_findings=parsed.get("key_findings", []),
                limitations=parsed.get("limitations", []),
                possible_improvements=parsed.get("possible_improvements", []),
                methodology_quality=parsed.get("methodology_quality", "moderate"),
                evidence_level=parsed.get("evidence_level", "moderate"),
                confidence_score=float(parsed.get("confidence_score", 0.5))
            )

        except json.JSONDecodeError as e:
            self.last_error = f"AI response was not valid JSON: {e}"
            logger.error(f"Failed to parse AI response as JSON: {e}")
            logger.error(f"Response text: {result_text[:500] if 'result_text' in dir() else 'N/A'}")
            return None
        except Exception as e:
            self.last_error = str(e)
            logger.error(f"Claude analysis failed: {e}")
            return None

    def _call_model(self, prompt: str) -> str:
        """Send the prompt to the configured endpoint and return the raw text reply.

        Raises RuntimeError with an HTTP status/body snippet on API errors so the
        failure reason can be surfaced in the report instead of silently skipped.
        """
        if self.mode == "openai":
            headers = {
                "api-key": self.api_key,
                "Content-Type": "application/json",
            }
            data = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            }
            response = requests.post(self.base_url, headers=headers, json=data,
                                     timeout=self.timeout)
        else:
            headers = {
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            data = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            }
            response = requests.post(f"{self.base_url}/v1/messages", headers=headers,
                                     json=data, timeout=self.timeout)

        if response.status_code >= 400:
            raise RuntimeError(
                f"HTTP {response.status_code} from {self.base_url}: {response.text[:300]}"
            )

        result = response.json()

        if self.mode == "openai":
            try:
                return result["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                raise RuntimeError(f"Unexpected OpenAI-style response: {str(result)[:300]}")

        return result["content"][0]["text"]


def get_summarizer(api_key: Optional[str] = None, base_url: Optional[str] = None, model: str = None):
    """
    Factory function to get the Claude summarizer.

    Args:
        api_key: API key (overrides env var)
        base_url: API base URL (overrides env var)
        model: Model name (uses default if None)

    Returns:
        ClaudeSummarizer instance
    """
    config = _analysis_config()
    chosen = model or (config.model if config else "glm-4.7")
    return ClaudeSummarizer(api_key=api_key, base_url=base_url, model=chosen)


def test_summarizer():
    """Test the summarizer with sample content."""
    summarizer = get_summarizer()

    test_title = "Phylogenetic analysis of influenza A virus evolution"
    test_content = """
    Abstract: We analyzed the evolutionary dynamics of influenza A viruses using
    phylogenetic methods. Our study included 500 sequences from 2010-2020.
    We found that mutation rate was 2.3 × 10^-3 substitutions per site per year.
    Key findings include identification of 3 major clades with distinct geographic
    distributions. Limitations include potential sampling bias toward urban areas.
    """

    print("Testing Claude API...")
    analysis = summarizer.analyze_paper(test_title, test_content)

    if analysis:
        print("Analysis successful!")
        print(json.dumps(analysis.to_dict(), indent=2))
    else:
        print("Analysis failed")


if __name__ == "__main__":
    test_summarizer()
