export interface ConfidenceRange {
  min: number;
  max: number;
  minExclusive: boolean;
  maxExclusive: boolean;
}

const NUMBER = "([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))";
const INVALID_RANGE = "Enter a confidence range between 0 and 1";

function validBound(value: number) {
  return Number.isFinite(value) && value >= 0 && value <= 1;
}

export function parseConfidenceRange(input: string): ConfidenceRange {
  const value = input.trim();
  const between = value.match(
    new RegExp(`^${NUMBER}\\s*(?:-|–|to)\\s*${NUMBER}$`, "i"),
  );
  if (between) {
    const min = Number(between[1]);
    const max = Number(between[2]);
    if (validBound(min) && validBound(max) && min <= max) {
      return {
        min,
        max,
        minExclusive: false,
        maxExclusive: false,
      };
    }
  }

  const comparison = value.match(new RegExp(`^(<=|>=|<|>)\\s*${NUMBER}$`));
  if (comparison) {
    const operator = comparison[1];
    const bound = Number(comparison[2]);
    if (validBound(bound)) {
      if (operator.startsWith(">")) {
        return {
          min: bound,
          max: 1,
          minExclusive: operator === ">",
          maxExclusive: false,
        };
      }
      return {
        min: 0,
        max: bound,
        minExclusive: false,
        maxExclusive: operator === "<",
      };
    }
  }

  throw new Error(INVALID_RANGE);
}
