// rjc copies this file to Source/<Module>/native/ in the exported UE project.
#include "../RjRuntime.h"

RJValue n_reportScore(ARjRuntime* R, const TArray<RJValue>& Args) {
  const double Score = Args.Num() ? RJAsNum(Args[0]) : 0.0;
  UE_LOG(LogTemp, Display, TEXT("score: %g"), Score);
  return RJNull();
}
