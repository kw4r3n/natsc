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

}  // namespace
}  // namespace mozc::zenz_scorer
