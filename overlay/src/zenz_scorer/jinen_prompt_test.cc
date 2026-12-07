#include "zenz_scorer/jinen_prompt.h"

#include <string>

#include "testing/gunit.h"

namespace mozc::zenz_scorer {
namespace {

TEST(JinenPromptTest, NormalizesCompatibilityCharactersAndKeepsControlTokens) {
  const std::string prompt = "\uee02ＡＩ①㍍\uee00ｶﾞｽ\uee01";
  const auto result = NormalizeJinenPrompt(prompt);
  ASSERT_TRUE(result.has_value());
  EXPECT_EQ(*result, "\uee02AI1メートル\uee00ガス\uee01");
  EXPECT_EQ(prompt, "\uee02ＡＩ①㍍\uee00ｶﾞｽ\uee01");
}

TEST(JinenPromptTest, PreservesCaseAndAlreadyNormalizedText) {
  const std::string prompt = "\uee02GitHub C++ UTF-8 HTTP/2\uee00ニホンゴ\uee01";
  const auto result = NormalizeJinenPrompt(prompt);
  ASSERT_TRUE(result.has_value());
  EXPECT_EQ(*result, prompt);
}

TEST(JinenPromptTest, DoesNotTruncateAtEmbeddedNull) {
  const auto result = NormalizeJinenPrompt(std::string("Ａ") + '\0' + "Ｂ");
  ASSERT_TRUE(result.has_value());
  EXPECT_EQ(*result, std::string("A") + '\0' + "B");
}

TEST(JinenPromptTest, RejectsMalformedUtf8) {
  EXPECT_FALSE(NormalizeJinenPrompt("\xc0\xaf").has_value());
  EXPECT_FALSE(NormalizeJinenPrompt("\xed\xa0\x80").has_value());
  EXPECT_FALSE(NormalizeJinenPrompt("\xe3\x81").has_value());
}

TEST(JinenPromptTest, HandlesEmptyPrompt) {
  const auto result = NormalizeJinenPrompt({});
  ASSERT_TRUE(result.has_value());
  EXPECT_TRUE(result->empty());
}

TEST(JinenPromptTest, TrimsLeftContextOnUtf8BoundaryWhenNfkcExpandsPastLimit) {
  std::string prompt = "\uee02";
  // Each "㍍" is 3 bytes in UTF-8 and expands to 12 bytes ("メートル") in NFKC.
  for (int i = 0; i < 800; ++i) {
    prompt += "㍍";
  }
  prompt += "\uee00ｶﾞｽ\uee01";
  ASSERT_LE(prompt.size(), kMaxJinenPromptBytes);

  const auto result = NormalizeJinenPrompt(prompt);
  ASSERT_TRUE(result.has_value());
  EXPECT_LE(result->size(), kMaxJinenPromptBytes);
  EXPECT_TRUE(result->starts_with("\uee02"));
  EXPECT_TRUE(result->ends_with("\uee00ガス\uee01"));
  // Trimmed result must remain valid UTF-8 and idempotent under NFKC.
  const auto again = NormalizeJinenPrompt(*result);
  ASSERT_TRUE(again.has_value());
  EXPECT_EQ(*again, *result);
}

TEST(JinenPromptTest, DropsEmptyLeftContextWhenOnlyBodyFits) {
  const std::string prompt = "\uee02㍍\uee00ｶﾞｽ\uee01";
  const std::string expected_body = "\uee00ガス\uee01";
  const auto result = NormalizeJinenPrompt(prompt, expected_body.size() + 2);
  ASSERT_TRUE(result.has_value());
  EXPECT_EQ(*result, expected_body);
}

TEST(JinenPromptTest, RejectsOversizedPromptWithoutTrimmableContext) {
  std::string prompt = "\uee00";
  for (int i = 0; i < 800; ++i) {
    prompt += "㍍";
  }
  prompt += "\uee01";
  EXPECT_FALSE(NormalizeJinenPrompt(prompt).has_value());
}

}  // namespace
}  // namespace mozc::zenz_scorer
