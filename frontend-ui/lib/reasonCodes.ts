const KNOWN_REASON_LABELS: Record<string, string> = {
  // Exposure / Catastrophe
  HIGH_CATASTROPHE_EXPOSURE_TX_COASTAL: "High catastrophe exposure in Texas coastal region",
  HIGH_CATASTROPHE_EXPOSURE_FL_COASTAL: "High catastrophe exposure in Florida coastal region",
  HIGH_CATASTROPHE_EXPOSURE_CA_WILDFIRE: "High catastrophe exposure due to California wildfire risk",
  COASTAL_WIND_HAIL_EXPOSURE: "Elevated wind and hail exposure in coastal zone",
  COASTAL_EXPOSURE_HIGH: "Property is within high coastal exposure zone",
  HIGH_WIND_EXPOSURE: "High wind exposure based on location and construction",
  EARTHQUAKE_ZONE_EXPOSURE: "Property located in earthquake-prone zone",

  // Construction
  FRAME_CONSTRUCTION_WIND_FIRE_VULNERABILITY: "Frame construction increases wind and fire vulnerability",
  FRAME_CONSTRUCTION_RISK: "Frame construction type elevates overall risk profile",
  OLDER_CONSTRUCTION_RISK: "Older construction year increases maintenance and system failure risk",
  MIXED_CONSTRUCTION_MODERATE_RISK: "Mixed construction type presents moderate risk factors",

  // Coverage / Limits
  FLOOD_EXCLUDED_WITH_STORM_EXPOSURE: "Flood is excluded but property has significant storm exposure",
  LIMIT_ABOVE_REPLACEMENT_COST_FLAG: "Requested coverage limit exceeds estimated replacement cost",
  LIMIT_BELOW_REPLACEMENT_COST: "Requested coverage limit is below estimated replacement cost",
  UNDERINSURED_PROPERTY: "Property appears underinsured relative to replacement value",
  OVERINSURED_PROPERTY: "Property appears overinsured relative to replacement value",
  DEDUCTIBLE_RATIO_VERY_LOW: "Deductible-to-limit ratio is unusually low",
  DEDUCTIBLE_RATIO_VERY_HIGH: "Deductible-to-limit ratio is unusually high",
  HIGH_DEDUCTIBLE_RATIO: "Deductible ratio is higher than typical underwriting range",
  LOW_DEDUCTIBLE_RATIO: "Deductible ratio is lower than typical underwriting range",

  // Loss History
  NO_PRIOR_LOSSES_FAVORABLE: "No prior losses in past 5 years — favorable risk indicator",
  LOW_PRIOR_LOSS_HISTORY: "Low prior loss history supports favorable risk profile",
  PRIOR_LOSS_COUNT_ELEVATED: "Prior loss count is elevated relative to underwriting guidelines",
  HIGH_PRIOR_LOSS_SEVERITY: "Prior loss dollar severity exceeds acceptable thresholds",
  MULTIPLE_PRIOR_CLAIMS: "Multiple prior claims within the 5-year window",
  RECENT_LARGE_LOSS: "Recent large loss event recorded in history",

  // Fraud / SIU
  OPEN_SIU_CASE: "Applicant has an open Special Investigations Unit case",
  PRIOR_POLICY_CANCELLATION: "Applicant has a prior policy cancellation on record",
  SIU_REFERRAL_RECOMMENDED: "SIU referral recommended based on risk indicators",
  LIMIT_TO_LOSS_MISMATCH: "Coverage limit-to-loss ratio raises concern",
  LOW_FRAUD_RISK: "Low fraud and SIU risk indicators",
  NO_SIU_FLAGS: "No SIU flags or fraud indicators detected",

  // Regulatory / Eligibility
  REGULATORY_ELIGIBLE: "Meets all state and product regulatory eligibility requirements",
  REGULATORY_REFER: "Regulatory review required for this state and product combination",
  REGULATORY_DECLINE: "Does not meet regulatory eligibility for this state or product",
  STATE_PRODUCT_ELIGIBLE: "State and product combination is eligible for underwriting",
  STATE_RESTRICTION: "State-specific restrictions apply to this line of business",

  // Credit
  GOOD_CREDIT_FAVORABLE: "Good credit band supports favorable risk assessment",
  EXCELLENT_CREDIT_FAVORABLE: "Excellent credit band is a strong positive indicator",
  FAIR_CREDIT_MODERATE_RISK: "Fair credit band indicates moderate risk",
  POOR_CREDIT_ELEVATED_RISK: "Poor credit band elevates overall risk profile",

  // Protection Class
  HIGH_PROTECTION_CLASS: "High protection class indicates limited fire response capability",
  LOW_PROTECTION_CLASS_FAVORABLE: "Low protection class indicates good fire response proximity",

  // Occupancy
  VACANT_PROPERTY_RISK: "Vacant property increases vandalism, liability, and maintenance risk",
  TENANT_OCCUPIED_MODERATE_RISK: "Tenant-occupied property has moderate risk considerations",

  // General
  ELIGIBLE: "Case meets all screening criteria for approval",
  REFER: "Case requires manual underwriter review",
  DECLINE: "Case does not meet minimum underwriting criteria",
};

export function formatReasonCode(code: string): string {
  if (!code) return "";

  const known = KNOWN_REASON_LABELS[code];
  if (known) return known;

  // Smart fallback: convert SCREAMING_SNAKE_CASE to readable sentence
  return code
    .split("_")
    .map((word, i) => {
      const lower = word.toLowerCase();
      // Keep 2-letter state codes uppercase
      if (word.length === 2 && /^[A-Z]{2}$/.test(word)) return word;
      // Capitalize first word, lowercase the rest
      if (i === 0) return lower.charAt(0).toUpperCase() + lower.slice(1);
      return lower;
    })
    .join(" ");
}
