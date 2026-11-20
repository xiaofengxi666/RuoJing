// Unreal Engine 5 标准库支持代码：随工程导出到 Source/<Module>/{RjValue.h,RjRuntime.h,RjRuntime.cpp}。
// 与 Web 的 rjcore 共享段逐函数对应：同一套步进顺序、同一套 AABB 物理、同一个随机数算法，
// 数值全部 double，逻辑在 IR 坐标系（右手系、Y 向上、米）里计算，只在渲染同步时转成 UE
// 坐标（Z 向上、厘米，(x,-z,y)*100）。生成的 RjGame.cpp 继承 ARjRuntime 并提供数据与处理器。

export const UE_VALUE_H = `#pragma once
// 若境 DSL 的 Unreal 动态值与运算。由 rjc 生成，请勿手改。
#include "CoreMinimal.h"
#include <cmath>
#include <charconv>
#include <limits>

struct RJVec { double X = 0, Y = 0, Z = 0; bool HasZ = true; };
struct RJEntity;

enum class RJType : uint8 { Null, Num, Str, Vec, Ent, Bool };

struct RJValue {
  RJType T = RJType::Null;
  double N = 0.0;
  bool B = false;
  FString S;
  RJVec V;
  RJEntity* E = nullptr;
};

inline RJValue RJNull() { return {}; }
inline RJValue RJNum(double N) { RJValue V; V.T = RJType::Num; V.N = N; return V; }
inline RJValue RJBool(bool B) { RJValue V; V.T = RJType::Bool; V.B = B; return V; }
inline RJValue RJStr(const FString& S) { RJValue V; V.T = RJType::Str; V.S = S; return V; }
inline RJValue RJFromVec(const RJVec& A) { RJValue V; V.T = RJType::Vec; V.V = A; return V; }
inline RJValue RJVec2(double X, double Y) { RJVec A; A.X = X; A.Y = Y; A.HasZ = false; return RJFromVec(A); }
inline RJValue RJVec3(double X, double Y, double Z) { RJVec A; A.X = X; A.Y = Y; A.Z = Z; return RJFromVec(A); }
inline RJValue RJEnt(RJEntity* E) { RJValue V; V.T = RJType::Ent; V.E = E; return V; }

inline bool RJIsVec(const RJValue& V) { return V.T == RJType::Vec; }

inline bool RJTruth(const RJValue& V) {
  switch (V.T) {
    case RJType::Null: return false;
    case RJType::Num: return V.N != 0.0 && V.N == V.N;
    case RJType::Str: return V.S.Len() > 0;
    case RJType::Bool: return V.B;
    case RJType::Ent: return V.E != nullptr;
    default: return true;
  }
}

inline double RJAsNum(const RJValue& V) {
  switch (V.T) {
    case RJType::Num: return V.N;
    case RJType::Bool: return V.B ? 1.0 : 0.0;
    case RJType::Str: return FCString::Atof(*V.S);
    case RJType::Null: return 0.0;
    default: return std::numeric_limits<double>::quiet_NaN();
  }
}

inline FString RJNumStr(double N) {
  if (std::isnan(N)) return TEXT("NaN");
  if (std::isinf(N)) return N > 0 ? TEXT("Infinity") : TEXT("-Infinity");
  char Buf[64];
  auto Res = std::to_chars(Buf, Buf + sizeof(Buf) - 1, N);
  *Res.ptr = '\\0';
  return FString(Buf);
}

inline FString RJToStr(const RJValue& V) {
  switch (V.T) {
    case RJType::Num: return RJNumStr(V.N);
    case RJType::Str: return V.S;
    case RJType::Bool: return V.B ? TEXT("true") : TEXT("false");
    case RJType::Null: return TEXT("null");
    default: return TEXT("[object Object]");
  }
}

// 状态表/属性表的统一入口：返回引用，读取与分量赋值都走这里。
inline RJValue& RJGet(TMap<FString, RJValue>& M, const FString& Key) { return M.FindOrAdd(Key); }

static RJValue RJVop(const RJValue& A, const RJValue& B, double (*F)(double, double)) {
  const bool AV = RJIsVec(A), BV = RJIsVec(B);
  RJVec R;
  R.X = F(AV ? A.V.X : RJAsNum(A), BV ? B.V.X : RJAsNum(B));
  R.Y = F(AV ? A.V.Y : RJAsNum(A), BV ? B.V.Y : RJAsNum(B));
  R.HasZ = (AV && A.V.HasZ) || (BV && B.V.HasZ);
  R.Z = F(AV ? (A.V.HasZ ? A.V.Z : 0.0) : RJAsNum(A), BV ? (B.V.HasZ ? B.V.Z : 0.0) : RJAsNum(B));
  return RJFromVec(R);
}
static double RJAddN(double A, double B) { return A + B; }
static double RJSubN(double A, double B) { return A - B; }
static double RJMulN(double A, double B) { return A * B; }
static double RJDivN(double A, double B) { return A / B; }
static double RJModN(double A, double B) { return std::fmod(A, B); }
static double RJNegN(double A, double) { return -A; }

inline RJValue RJAdd(const RJValue& A, const RJValue& B) {
  if (RJIsVec(A) || RJIsVec(B)) return RJVop(A, B, RJAddN);
  if (A.T == RJType::Str || B.T == RJType::Str) return RJStr(RJToStr(A) + RJToStr(B));
  return RJNum(RJAsNum(A) + RJAsNum(B));
}
inline RJValue RJSub(const RJValue& A, const RJValue& B) { return RJIsVec(A) || RJIsVec(B) ? RJVop(A, B, RJSubN) : RJNum(RJAsNum(A) - RJAsNum(B)); }
inline RJValue RJMul(const RJValue& A, const RJValue& B) { return RJIsVec(A) || RJIsVec(B) ? RJVop(A, B, RJMulN) : RJNum(RJAsNum(A) * RJAsNum(B)); }
inline RJValue RJDiv(const RJValue& A, const RJValue& B) { return RJIsVec(A) || RJIsVec(B) ? RJVop(A, B, RJDivN) : RJNum(RJAsNum(A) / RJAsNum(B)); }
inline RJValue RJMod(const RJValue& A, const RJValue& B) { return RJIsVec(A) || RJIsVec(B) ? RJVop(A, B, RJModN) : RJNum(std::fmod(RJAsNum(A), RJAsNum(B))); }
inline RJValue RJNeg(const RJValue& A) { return RJIsVec(A) ? RJVop(A, RJNum(0.0), RJNegN) : RJNum(-RJAsNum(A)); }

inline bool RJEq(const RJValue& A, const RJValue& B) {
  if (RJIsVec(A) || RJIsVec(B)) {
    const bool AV = RJIsVec(A), BV = RJIsVec(B);
    const bool za = AV && A.V.HasZ, zb = BV && B.V.HasZ;
    return za == zb
      && (AV ? A.V.X : RJAsNum(A)) == (BV ? B.V.X : RJAsNum(B))
      && (AV ? A.V.Y : RJAsNum(A)) == (BV ? B.V.Y : RJAsNum(B))
      && (!za || (AV ? A.V.Z : 0.0) == (BV ? B.V.Z : 0.0));
  }
  if (A.T != B.T) return false;
  switch (A.T) {
    case RJType::Num: return A.N == B.N;
    case RJType::Str: return A.S == B.S;
    case RJType::Bool: return A.B == B.B;
    case RJType::Ent: return A.E == B.E;
    case RJType::Null: return true;
    default: return true;
  }
}

inline double RJLen(const RJValue& V) {
  const double z = V.V.HasZ ? V.V.Z : 0.0;
  return std::sqrt(V.V.X * V.V.X + V.V.Y * V.V.Y + z * z);
}
inline RJValue RJDist(const RJValue& A, const RJValue& B) { return RJNum(RJLen(RJSub(A, B))); }
inline RJValue RJNorm(const RJValue& V) { const double l = RJLen(V); return RJDiv(V, RJNum(l == 0.0 ? 1.0 : l)); }
inline RJValue RJAbs(const RJValue& V) {
  if (RJIsVec(V)) {
    RJVec R = V.V;
    R.X = std::fabs(R.X); R.Y = std::fabs(R.Y); R.Z = std::fabs(R.Z);
    return RJFromVec(R);
  }
  return RJNum(std::fabs(RJAsNum(V)));
}
inline double RJClampN(double V, double Lo, double Hi) { return std::max(Lo, std::min(Hi, V)); }
inline RJValue RJClamp(const RJValue& V, const RJValue& Lo, const RJValue& Hi) { return RJNum(RJClampN(RJAsNum(V), RJAsNum(Lo), RJAsNum(Hi))); }
inline RJValue RJMin(const RJValue& A, const RJValue& B) { return RJNum(std::min(RJAsNum(A), RJAsNum(B))); }
inline RJValue RJMax(const RJValue& A, const RJValue& B) { return RJNum(std::max(RJAsNum(A), RJAsNum(B))); }

inline FString RJHx(double R, double G, double B) {
  auto Hex = [](double N) {
    const int v = (int)std::lround(RJClampN(N, 0.0, 1.0) * 255.0);
    return FString::Printf(TEXT("%02x"), v);
  };
  return TEXT("#") + Hex(R) + Hex(G) + Hex(B);
}

inline FString RJColorHex(const FString& Color) {
  FString Hex = Color.StartsWith(TEXT("#")) ? Color.Mid(1) : Color;
  if (Hex.Len() == 3) Hex = FString::Printf(TEXT("%c%c%c%c%c%c"), Hex[0], Hex[0], Hex[1], Hex[1], Hex[2], Hex[2]);
  return Hex;
}
inline double RJColorPart(const RJValue& C, const FString& K) {
  const FString Hex = RJColorHex(C.S);
  const uint32 N = FCString::Strtoi(*Hex, nullptr, 16);
  if (K == TEXT("r")) return ((N >> 16) & 255) / 255.0;
  if (K == TEXT("g")) return ((N >> 8) & 255) / 255.0;
  if (K == TEXT("b")) return (N & 255) / 255.0;
  return 1.0;
}

// bounds 只在编译期 scatter 使用；运行时不应调用到
inline RJValue RJBounds(const RJValue&, const RJValue&) { return RJNull(); }
`;

export const UE_RUNTIME_H = `#pragma once
// 若境 DSL 的 Unreal 运行时：数据驱动的实体模拟 + 代码搭建场景。由 rjc 生成，请勿手改。
#include "CoreMinimal.h"
#include "RjValue.h"
#include "GameFramework/Actor.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/HUD.h"
#include "RjRuntime.generated.h"

class ARjRuntime;
class ARjHud;
class ARjController;
class ACameraActor;
class USkeletalMeshComponent;

struct FRJTrack { TArray<double> T; TArray<RJVec> V; };
struct FRJAnimDef {
  FString Name;
  int32 Mode = 0; // 0 once / 1 loop / 2 pingpong
  bool Auto = false, Ease = false;
  double D = 0;
  bool HasPos = false, HasRot = false, HasScale = false, HasColor = false;
  FRJTrack Pos, Rot, Scale, Color;
};
struct FRJAnimState { bool On = false; double T = 0; bool HasLp = false, HasLr = false; RJVec Lp, Lr; };
struct FRJMeshDesc { FString Shape; TMap<FString, double> P; FString Mat; FString Path; };
struct FRJKid {
  FString Type, Name;
  double At[3] = {0, 0, 0};
  bool HasRot = false, HasScale = false;
  double Rot[3] = {0, 0, 0}, Scale[3] = {1, 1, 1};
};
struct FRJRigid { double Mass = 1; bool Kinematic = false, FreezeRotation = false; double Gravity = 1; };
using FRJHandlerFn = TFunction<RJValue(ARjRuntime*, RJEntity*, double, RJEntity*)>;
struct FRJHandler {
  FRJHandlerFn Fn;
  FString Filter;              // collide/trigger 类型过滤（空 = 任意实体）
  double Interval = 0, T = 0;  // timer
  FString Input;               // input 事件名
};
struct FRJTypeDesc {
  FString Name;
  bool HasMesh = false;
  FRJMeshDesc Mesh;
  bool HasCollider = false, ColliderNone = false;
  FRJMeshDesc Collider;
  bool IsTrigger = false;
  bool HasRB = false;
  FRJRigid RB;
  TArray<FString> Tags;
  bool HasAudio = false;
  FString AudioPath;
  bool AudioLoop = false;
  bool HasRot = false, HasScale = false;
  RJValue Rot, Scale;
  TArray<FRJKid> Kids;
  TArray<FRJAnimDef> Anims;
  TFunction<void(ARjRuntime*, RJEntity*)> PropsInit;
  FRJHandlerFn Start, Update;
  TArray<FRJHandler> Collide, TriggerHandlers, Timer, Input;
};

struct RJEntity {
  int32 Id = 0;
  FString Type;
  RJValue Pos = RJVec3(0, 0, 0), Rot = RJVec3(0, 0, 0), Scl = RJVec3(1, 1, 1);
  RJValue Vel = RJVec3(0, 0, 0), Mv = RJVec3(0, 0, 0), Off = RJVec3(0, 0, 0);
  RJVec We, Ws = RJVec{1, 1, 1, true}, S0 = RJVec{1, 1, 1, true};
  double Yaw = 0;
  bool Grounded = false, Alive = true, Dead = false, IsTrigger = false;
  TMap<FString, RJValue> Props;
  TMap<FString, RJEntity*> Refs;
  RJEntity* Parent = nullptr;
  bool HasCol = false;
  RJVec Col;
  bool HasRB = false;
  FRJRigid RB;
  FString Tag;
  AActor* Obj = nullptr;
  FVector MeshScale = FVector::OneVector;
  bool HasRotVel = false;
  RJVec RotVel;
  FRJHandlerFn Start, Update;
  TArray<FRJHandler> Collide, TriggerHandlers, Timer, Input;
  TArray<FRJAnimDef> Adefs;
  TArray<FRJAnimState> An;
  FString Tint, TintOn;
  int32 Stamp = 0;
  bool HasWm = false;
  double Wm[9] = {0};
  FString AudioPath;
  FString ModelStem, ModelClip;
  bool ModelLoop = true;
  double ModelSpeed = 1.0;
  TWeakObjectPtr<USkeletalMeshComponent> ModelMesh;
};

struct FRJInitial { FString Type; bool HasPos = false; RJVec Pos; TFunction<RJValue(ARjRuntime*)> At; };
struct FRJCam {
  int32 Mode = 0; // 0 fixed / 1 follow
  FString Target;
  double Height = 7, Distance = 10, Lerp = 8, Ahead = 0;
  double At[3] = {0, 8, 12}, Look[3] = {0, 0, 0}, Fov = 60;
};
struct FRJLight {
  int32 Kind = 0; // 0 ambient / 1 sun / 2 point
  double Intensity = 1;
  FString Color = TEXT("#ffffff");
  double Dir[3] = {5, 10, 4};
  bool Shadow = false;
  double At[3] = {0, 3, 0}, Range = 20;
};
struct FRJMat {
  FString Color = TEXT("#ffffff");
  double Metallic = 0, Roughness = 0.8, Emission = 0, Opacity = 1;
  FString EmissiveColor, Texture, Asset, DreamShaderAsset;
  bool HasEmissiveColor = false, HasTexture = false;
};
struct FRJAudio { FString Path; double Volume = 1; bool Loop = false; };
struct FRJUiItem {
  FString K;                 // text / button / bar
  FString At = TEXT("topLeft");
  bool AtIsPoint = false;
  double AtX = 0, AtY = 0;
  double Size = 18, Width = 160;
  FString Color = TEXT("#ffffff"), Text, Align = TEXT("left");
  TFunction<RJValue(ARjRuntime*)> Get;
  TFunction<void(ARjRuntime*)> On;
};
struct FRJGameState {
  TArray<TUniquePtr<RJEntity>> Ents;
  TSet<FString> Contacts;
  bool Over = false;
  FString Result, Msg;
  double Time = 0;
  bool Paused = false;
  int32 Seq = 0, Stamp = 0;
};
struct FRJInput {
  TSet<FString> Held, PressedKeys, Pad;
  bool HasJoy = false;
  double JoyX = 0, JoyY = 0;
  bool TapF = false;
  double PtrX = 0, PtrY = 0;
};

UCLASS()
class ARjRuntime : public AActor {
  GENERATED_BODY()
public:
  ARjRuntime();
  virtual void BeginPlay() override;
  virtual void Tick(float Dt) override;
  /** 由 RjGame.cpp 覆盖：填充 DIM/MATS/AUDIOS/S/W/TYPES/INITIAL/UIS/CAM/LIGHTS/SKY/EXT 与 WhensFn。 */
  virtual void SetupData() {}
  void Boot();
  void TickLogic(double Dt);

  FString DIM = TEXT("2d");
  TMap<FString, FRJMat> MATS;
  TMap<FString, FRJAudio> AUDIOS;
  TMap<FString, FRJTypeDesc> TYPES;
  TArray<FRJInitial> INITIAL;
  TArray<FRJUiItem> UIS;
  FRJCam CAM;
  TArray<FRJLight> LIGHTS;
  struct FRJSky { FString Color = TEXT("#10131a"); double Fog = 0; } SKY;
  struct FRJExtent { double W = 20, H = 15; } EXT;
  TMap<FString, RJValue> S;
  TArray<bool> W;
  TFunction<void()> WhensFn;

  FRJGameState G;
  FRJInput In;
  TMap<FString, RJValue> InitS;
  ARjHud* Hud = nullptr;
  ARjController* Controller = nullptr;
  ACameraActor* Cam = nullptr;
  FVector CamPos = FVector::ZeroVector;
  bool CamInit = false;

  // ===== 标准库（生成的处理器经 R-> 调用）=====
  RJValue InAxis2(const RJValue& Name);
  RJValue InPressed(const RJValue& Name);
  RJValue InDown(const RJValue& Name);
  RJValue InPointer();
  RJValue InTap();
  void AfterFrame();
  void ActMove(RJEntity* E, const RJValue& V);
  void ActMoveTo(RJEntity* E, const RJValue& V);
  void ActImpulse(RJEntity* E, const RJValue& V);
  void ActSpin(RJEntity* E, const RJValue& V);
  void ActFace(RJEntity* E, const RJValue& V);
  void ActDestroy(const RJValue& V);
  RJEntity* SpawnEnt(const FString& Type, const RJValue* At, RJEntity* Parent, const FRJKid* Kid);
  RJValue SpawnFromCall(const TArray<RJValue>& Args);
  void SweepDead();
  void RestartGame();
  void EndGame(const RJValue& Result, const RJValue& Msg);
  void PlayAudioByName(const RJValue& Name);
  void PlayPath(const FString& Path, double Volume, bool Loop);
  void Log(const RJValue& V);
  RJValue Rand(const TArray<RJValue>& Args);
  RJValue Randi(const RJValue& A, const RJValue& B);
  void AnimPlay(const RJValue& E, const RJValue& Name);
  void AnimStop(const RJValue& E, const RJValue& Name);
  RJValue AnimOn(const RJValue& E, const RJValue& Name);
  void ModelPlay(const RJValue& E, const RJValue& Name, const RJValue& Loop = RJBool(true), const RJValue& Speed = RJNum(1));
  void ModelStop(const RJValue& E);
  RJValue ModelOn(const RJValue& E, const RJValue& Name);
  void Attach(const TArray<RJValue>& Args);
  void Detach(const RJValue& C);
  RJValue Dummy;

  // ===== 内部实现（与 rjcore 共享段逐函数对应）=====
  void Place(RJEntity* E);
  void Refresh(RJEntity* E, int32 Depth);
  void SyncTree();
  bool SameTree(RJEntity* A, RJEntity* B);
  void KillOrphans();
  void InitEnt(RJEntity* E, const FRJTypeDesc& Desc, RJEntity* Parent, const FRJKid* Kid);
  void InitAnims(RJEntity* E);
  void StepAnims(RJEntity* E, double Dt);
  void StepPhysics(double Dt);
  void StepPhysics2d(double Dt);
  void ApplyTransform(RJEntity* E);
  void RunFiltered(RJEntity* Self, RJEntity* Other, double Dt, const FRJHandler& H);
  RJEntity* FirstAlive(const FString& Type);
  void BuildWorld();
  void MakeMesh(RJEntity* E, const FRJTypeDesc& Desc);
  double Rnd();
  uint32 SeedState = 0;
  bool Seeded = false;
};

UCLASS()
class ARjGameMode : public AGameModeBase {
  GENERATED_BODY()
public:
  ARjGameMode();
  virtual void BeginPlay() override;
};

UCLASS()
class ARjController : public APlayerController {
  GENERATED_BODY()
public:
  ARjController();
  ARjRuntime* R = nullptr;
  virtual void PlayerTick(float Dt) override;
};

UCLASS()
class ARjHud : public AHUD {
  GENERATED_BODY()
public:
  ARjRuntime* R = nullptr;
  virtual void DrawHUD() override;
  bool Click(float X, float Y);
private:
  struct FRJButton { float X, Y, W, H; int32 Index; };
  TArray<FRJButton> Buttons;
};

/** 由 RjGame.cpp 实现：创建继承 ARjRuntime 的本游戏运行时。 */
ARjRuntime* SpawnRjGame(UWorld* World);
`;

export const UE_RUNTIME_CPP = `#include "RjRuntime.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Animation/AnimSequence.h"
#include "Components/SkyLightComponent.h"
#include "Engine/SkyLight.h"
#include "Engine/DirectionalLight.h"
#include "Engine/PointLight.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/PointLightComponent.h"
#include "Engine/ExponentialHeightFog.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"
#include "Kismet/GameplayStatics.h"
#include "Sound/SoundWave.h"
#include "Components/AudioComponent.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Misc/PackageName.h"
#include "HAL/PlatformMisc.h"
#include "TimerManager.h"

// ===== 坐标换算：逻辑（右手、Y 上、米）→ 渲染（左手、Z 上、厘米）=====
static FVector UePos(const RJVec& V) { return FVector(V.X * 100.0, -V.Z * 100.0, V.Y * 100.0); }
static FVector UeScale(const RJVec& V) { return FVector(V.X, V.Z, V.Y); }
static FLinearColor UeColor(const FString& Hex, double Alpha = 1.0) {
  const FString H = RJColorHex(Hex);
  const uint32 N = FCString::Strtoi(*H, nullptr, 16);
  return FLinearColor(((N >> 16) & 255) / 255.0f, ((N >> 8) & 255) / 255.0f, (N & 255) / 255.0f, (float)Alpha);
}
static FRotator UeLookAt(const FVector& From, const FVector& To) {
  return FRotationMatrix::MakeFromX(To - From).Rotator();
}

ARjRuntime::ARjRuntime() {
  PrimaryActorTick.bCanEverTick = true;
}

void ARjRuntime::BeginPlay() {
  Super::BeginPlay();
}

ARjGameMode::ARjGameMode() {
  DefaultPawnClass = nullptr;
  PlayerControllerClass = ARjController::StaticClass();
  HUDClass = ARjHud::StaticClass();
}

void ARjGameMode::BeginPlay() {
  Super::BeginPlay();
  ARjRuntime* R = SpawnRjGame(GetWorld());
  if (!R) return;
  APlayerController* PC = GetWorld()->GetFirstPlayerController();
  R->Controller = Cast<ARjController>(PC);
  R->Hud = Cast<ARjHud>(PC ? PC->GetHUD() : nullptr);
  if (R->Controller) R->Controller->R = R;
  if (R->Hud) R->Hud->R = R;
  R->Boot();
}

ARjController::ARjController() {
  bShowMouseCursor = true;
  bEnableClickEvents = true;
  bEnableMouseOverEvents = true;
}

void ARjController::PlayerTick(float Dt) {
  Super::PlayerTick(Dt);
  if (!R) return;
  struct FRJKey { FKey Key; const TCHAR* Name; };
  static const FRJKey Keys[] = {
    {EKeys::W, TEXT("KeyW")}, {EKeys::A, TEXT("KeyA")}, {EKeys::S, TEXT("KeyS")}, {EKeys::D, TEXT("KeyD")},
    {EKeys::Left, TEXT("ArrowLeft")}, {EKeys::Right, TEXT("ArrowRight")},
    {EKeys::Up, TEXT("ArrowUp")}, {EKeys::Down, TEXT("ArrowDown")},
    {EKeys::SpaceBar, TEXT("Space")}, {EKeys::Enter, TEXT("Enter")}, {EKeys::E, TEXT("KeyE")},
    {EKeys::Escape, TEXT("Escape")}, {EKeys::P, TEXT("KeyP")},
  };
  for (const FRJKey& K : Keys) {
    const FString Name(K.Name);
    const bool Down = IsInputKeyDown(K.Key);
    const bool Was = R->In.Held.Contains(Name);
    if (Down && !Was) {
      R->In.Held.Add(Name);
      if (Name == TEXT("Space")) R->In.PressedKeys.Add(TEXT("jump"));
      if (Name == TEXT("Enter") || Name == TEXT("KeyE")) R->In.PressedKeys.Add(TEXT("action"));
      if (Name == TEXT("Escape") || Name == TEXT("KeyP")) R->G.Paused = !R->G.Paused;
    } else if (!Down && Was) {
      R->In.Held.Remove(Name);
    }
  }
  float MX = 0, MY = 0;
  if (GetMousePosition(MX, MY)) {
    int32 VW = 0, VH = 0;
    GetViewportSize(VW, VH);
    if (VW > 0 && VH > 0) {
      R->In.PtrX = MX / VW * 2.0 - 1.0;
      R->In.PtrY = 1.0 - MY / VH * 2.0;
    }
    if (WasInputKeyJustPressed(EKeys::LeftMouseButton)) {
      const bool Handled = R->Hud && R->Hud->Click(MX, MY);
      if (!Handled) R->In.TapF = true;
    }
  }
}

// ===== 输入（与 rjcore 的 In 一致）=====
static const TCHAR* RJKeyFor(const FString& Name, int32 Index) {
  if (Name == TEXT("jump")) return Index == 0 ? TEXT("Space") : TEXT("");
  if (Name == TEXT("action")) return Index == 0 ? TEXT("Enter") : Index == 1 ? TEXT("KeyE") : TEXT("");
  if (Name == TEXT("pause")) return Index == 0 ? TEXT("Escape") : Index == 1 ? TEXT("KeyP") : TEXT("");
  return TEXT("");
}

RJValue ARjRuntime::InAxis2(const RJValue& Name) {
  if (Name.S != TEXT("move")) return RJVec2(0, 0);
  auto Held = [this](const TCHAR* K) { return In.Held.Contains(K) ? 1.0 : 0.0; };
  double X = Held(TEXT("KeyD")) + Held(TEXT("ArrowRight")) > 0 ? 1.0 : 0.0;
  if (Held(TEXT("KeyA")) + Held(TEXT("ArrowLeft")) > 0) X -= 1.0;
  double Y = Held(TEXT("KeyW")) + Held(TEXT("ArrowUp")) > 0 ? 1.0 : 0.0;
  if (Held(TEXT("KeyS")) + Held(TEXT("ArrowDown")) > 0) Y -= 1.0;
  if (In.HasJoy) { X += In.JoyX; Y += In.JoyY; }
  const double L = std::sqrt(X * X + Y * Y);
  return L > 1.0 ? RJVec2(X / L, Y / L) : RJVec2(X, Y);
}
RJValue ARjRuntime::InPressed(const RJValue& Name) { return RJBool(In.PressedKeys.Contains(Name.S)); }
RJValue ARjRuntime::InDown(const RJValue& Name) {
  if (In.Pad.Contains(Name.S)) return RJBool(true);
  for (int32 i = 0; i < 2; i++) {
    const TCHAR* K = RJKeyFor(Name.S, i);
    if (K[0] && In.Held.Contains(K)) return RJBool(true);
  }
  return RJBool(false);
}
RJValue ARjRuntime::InPointer() { return RJVec2(In.PtrX, In.PtrY); }
RJValue ARjRuntime::InTap() { return RJBool(In.TapF); }
void ARjRuntime::AfterFrame() { In.PressedKeys.Reset(); In.TapF = false; }

// ===== 实体行为（与 act3d/act2d 一致）=====
void ARjRuntime::ActMove(RJEntity* E, const RJValue& V) {
  if (!E) return;
  if (DIM == TEXT("3d")) {
    if (V.V.HasZ) { E->Mv.V.X = V.V.X; E->Mv.V.Y = V.V.Y; E->Mv.V.Z = V.V.Z; }
    else { E->Mv.V.X = V.V.X; E->Mv.V.Y = 0; E->Mv.V.Z = -V.V.Y; }
  } else {
    E->Mv.V.X = V.V.X;
    E->Mv.V.Y = V.V.HasZ ? V.V.Z : V.V.Y;
  }
}
void ARjRuntime::ActMoveTo(RJEntity* E, const RJValue& V) {
  if (!E) return;
  E->Pos.V.X = V.V.X;
  if (DIM == TEXT("3d")) {
    if (V.V.HasZ) { E->Pos.V.Y = V.V.Y; E->Pos.V.Z = V.V.Z; }
    else E->Pos.V.Z = -V.V.Y;
  } else {
    E->Pos.V.Y = V.V.HasZ ? V.V.Z : V.V.Y;
  }
}
void ARjRuntime::ActImpulse(RJEntity* E, const RJValue& V) {
  if (!E) return;
  E->Vel.V.X += V.V.X;
  E->Vel.V.Y += V.V.HasZ ? V.V.Z : V.V.Y;
  if (DIM == TEXT("3d")) E->Vel.V.Z += V.V.HasZ ? V.V.Z : 0.0;
}
void ARjRuntime::ActSpin(RJEntity* E, const RJValue& V) {
  if (!E) return;
  E->HasRotVel = true;
  if (DIM == TEXT("3d")) E->RotVel = V.V;
  else E->RotVel = RJVec{0, 0, V.V.HasZ ? V.V.Z : V.V.X, true};
}
void ARjRuntime::ActFace(RJEntity* E, const RJValue& V) {
  if (!E) return;
  if (DIM == TEXT("3d")) {
    const double dx = V.V.X, dz = V.V.HasZ ? V.V.Z : -V.V.Y;
    if (dx != 0.0 || dz != 0.0) E->Yaw = std::atan2(dx, dz);
  } else {
    if (V.V.X != 0.0 || V.V.Y != 0.0) E->Rot.V.Z = std::atan2(V.V.Y, V.V.X) * 180.0 / PI;
  }
}
void ARjRuntime::ActDestroy(const RJValue& V) { if (V.E) V.E->Dead = true; }

// ===== 层级（与 RJ_TREE 一致）=====
static void RJRotMat(const RJVec& R, double Yaw, double* M) {
  const double D2R = PI / 180.0;
  const double a = R.X * D2R, b = R.Y * D2R + Yaw, c = R.Z * D2R;
  const double ca = std::cos(a), sa = std::sin(a), cb = std::cos(b), sb = std::sin(b), cc = std::cos(c), sc = std::sin(c);
  M[0] = cb * cc; M[1] = -cb * sc; M[2] = sb;
  M[3] = ca * sc + sa * cc * sb; M[4] = ca * cc - sa * sc * sb; M[5] = -sa * cb;
  M[6] = sa * sc - ca * cc * sb; M[7] = sa * cc + ca * sc * sb; M[8] = ca * cb;
}
static void RJMulMat(const double* A, const double* B, double* O) {
  for (int32 i = 0; i < 3; i++)
    for (int32 j = 0; j < 3; j++)
      O[i * 3 + j] = A[i * 3 + 0] * B[0 * 3 + j] + A[i * 3 + 1] * B[1 * 3 + j] + A[i * 3 + 2] * B[2 * 3 + j];
}
static void RJMatOf(RJEntity* E) {
  if (!E->HasWm) { RJRotMat(E->Rot.V, E->Yaw, E->Wm); E->HasWm = true; }
}
void ARjRuntime::Place(RJEntity* E) {
  RJEntity* P = E->Parent;
  const double D2R = PI / 180.0;
  if (!P) {
    E->HasWm = false;
    E->We.X = E->Rot.V.X * D2R;
    E->We.Y = E->Rot.V.Y * D2R + E->Yaw;
    E->We.Z = E->Rot.V.Z * D2R;
    E->Ws.X = E->Scl.V.X; E->Ws.Y = E->Scl.V.Y; E->Ws.Z = E->Scl.V.Z;
    return;
  }
  RJMatOf(P);
  const double* M = P->Wm;
  const double x = E->Off.V.X * P->Ws.X, y = E->Off.V.Y * P->Ws.Y, z = E->Off.V.Z * P->Ws.Z;
  E->Pos.V.X = P->Pos.V.X + (M[0] * x + M[1] * y + M[2] * z);
  E->Pos.V.Y = P->Pos.V.Y + (M[3] * x + M[4] * y + M[5] * z);
  E->Pos.V.Z = P->Pos.V.Z + (M[6] * x + M[7] * y + M[8] * z);
  double Own[9];
  RJRotMat(E->Rot.V, E->Yaw, Own);
  RJMulMat(M, Own, E->Wm);
  E->HasWm = true;
  const double* m = E->Wm;
  E->We.Y = std::asin(std::max(-1.0, std::min(1.0, m[2])));
  if (std::fabs(m[2]) < 0.9999999) { E->We.X = std::atan2(-m[5], m[8]); E->We.Z = std::atan2(-m[1], m[0]); }
  else { E->We.X = std::atan2(m[7], m[4]); E->We.Z = 0; }
  E->Ws.X = P->Ws.X * E->Scl.V.X; E->Ws.Y = P->Ws.Y * E->Scl.V.Y; E->Ws.Z = P->Ws.Z * E->Scl.V.Z;
}
void ARjRuntime::Refresh(RJEntity* E, int32 Depth) {
  if (E->Parent && Depth < 32) Refresh(E->Parent, Depth + 1);
  Place(E);
}
static void RJSyncEnt(ARjRuntime* R, RJEntity* E, int32 Stamp, int32 Depth) {
  if (E->Stamp == Stamp) return;
  E->Stamp = Stamp;
  if (E->Parent && Depth < 32) RJSyncEnt(R, E->Parent, Stamp, Depth + 1);
  R->Place(E);
}
void ARjRuntime::SyncTree() {
  const int32 Stamp = ++G.Stamp;
  for (auto& E : G.Ents) RJSyncEnt(this, E.Get(), Stamp, 0);
}
static RJEntity* RJRootOf(RJEntity* E) { int32 n = 0; while (E->Parent && n++ < 32) E = E->Parent; return E; }
bool ARjRuntime::SameTree(RJEntity* A, RJEntity* B) {
  return (A->Parent || B->Parent) ? RJRootOf(A) == RJRootOf(B) : false;
}
void ARjRuntime::KillOrphans() {
  for (auto& E : G.Ents) {
    RJEntity* P = E->Parent;
    int32 n = 0;
    while (P && !E->Dead && n++ < 32) { if (P->Dead) E->Dead = true; P = P->Parent; }
  }
}
void ARjRuntime::Attach(const TArray<RJValue>& Args) {
  if (Args.Num() < 2) return;
  RJEntity* C = Args[0].E;
  RJEntity* P = Args[1].E;
  if (!C || !P || C == P) return;
  for (RJEntity* Q = P; Q; Q = Q->Parent) if (Q == C) return;
  Refresh(P, 0);
  if (Args.Num() >= 3 && RJIsVec(Args[2])) {
    C->Off.V = Args[2].V;
    C->Off.V.HasZ = true;
  } else {
    RJMatOf(P);
    const double* M = P->Wm;
    const double dx = C->Pos.V.X - P->Pos.V.X, dy = C->Pos.V.Y - P->Pos.V.Y, dz = C->Pos.V.Z - P->Pos.V.Z;
    C->Off.V.X = (M[0] * dx + M[3] * dy + M[6] * dz) / (P->Ws.X == 0.0 ? 1.0 : P->Ws.X);
    C->Off.V.Y = (M[1] * dx + M[4] * dy + M[7] * dz) / (P->Ws.Y == 0.0 ? 1.0 : P->Ws.Y);
    C->Off.V.Z = (M[2] * dx + M[5] * dy + M[8] * dz) / (P->Ws.Z == 0.0 ? 1.0 : P->Ws.Z);
  }
  C->Parent = P;
  C->Vel.V.X = C->Vel.V.Y = C->Vel.V.Z = 0;
  Place(C);
}
void ARjRuntime::Detach(const RJValue& V) {
  RJEntity* C = V.E;
  if (!C || !C->Parent) return;
  Refresh(C, 0);
  C->Parent = nullptr;
  Place(C);
}
void ARjRuntime::InitEnt(RJEntity* E, const FRJTypeDesc& Desc, RJEntity* Parent, const FRJKid* Kid) {
  E->Parent = nullptr;
  E->Off = RJVec3(0, 0, 0);
  E->HasWm = false;
  E->We = RJVec{};
  E->Ws = RJVec{1, 1, 1, true};
  E->Stamp = 0;
  E->Refs.Reset();
  E->Tint = E->TintOn = TEXT("");
  E->Adefs = Desc.Anims;
  E->An.Reset();
  if (Kid) {
    E->Parent = Parent;
    E->Off = RJVec3(Kid->At[0], Kid->At[1], Kid->At[2]);
    if (Kid->HasRot) E->Rot = RJVec3(Kid->Rot[0], Kid->Rot[1], Kid->Rot[2]);
    if (Kid->HasScale) E->Scl = RJVec3(Kid->Scale[0], Kid->Scale[1], Kid->Scale[2]);
  }
  E->S0 = E->Scl.V;
  Place(E);
}

// ===== 关键帧动画（与 RJ_ANIM 一致）=====
static RJVec RJSample(const FRJTrack& Tr, double Ts, bool Smooth) {
  const int32 N = Tr.T.Num();
  if (N == 0) return RJVec{};
  if (Ts <= Tr.T[0]) return Tr.V[0];
  if (Ts >= Tr.T[N - 1]) return Tr.V[N - 1];
  int32 i = 1;
  while (Tr.T[i] < Ts) i++;
  double U = (Ts - Tr.T[i - 1]) / (Tr.T[i] - Tr.T[i - 1]);
  if (Smooth) U = U * U * (3 - 2 * U);
  const RJVec& A = Tr.V[i - 1];
  const RJVec& B = Tr.V[i];
  RJVec R;
  R.X = A.X + (B.X - A.X) * U;
  R.Y = A.Y + (B.Y - A.Y) * U;
  R.Z = A.Z + (B.Z - A.Z) * U;
  return R;
}
static int32 RJAnimIndex(RJEntity* E, const FString& Name) {
  for (int32 i = 0; i < E->Adefs.Num(); i++) if (E->Adefs[i].Name == Name) return i;
  return -1;
}
void ARjRuntime::AnimPlay(const RJValue& V, const RJValue& Name) {
  RJEntity* E = V.E;
  const int32 i = E ? RJAnimIndex(E, Name.S) : -1;
  if (i < 0) return;
  const FRJAnimDef& A = E->Adefs[i];
  FRJAnimState& St = E->An[i];
  St.On = true;
  St.T = 0;
  St.HasLp = A.HasPos;
  St.HasLr = A.HasRot;
  if (A.HasPos) St.Lp = A.Pos.V[0];
  if (A.HasRot) St.Lr = A.Rot.V[0];
}
void ARjRuntime::AnimStop(const RJValue& V, const RJValue& Name) {
  RJEntity* E = V.E;
  const int32 i = E ? RJAnimIndex(E, Name.S) : -1;
  if (i >= 0) E->An[i].On = false;
}
RJValue ARjRuntime::AnimOn(const RJValue& V, const RJValue& Name) {
  RJEntity* E = V.E;
  const int32 i = E ? RJAnimIndex(E, Name.S) : -1;
  return RJBool(i >= 0 && E->An[i].On);
}
void ARjRuntime::InitAnims(RJEntity* E) {
  if (E->Adefs.Num() == 0) return;
  E->An.SetNum(E->Adefs.Num());
  for (const FRJAnimDef& A : E->Adefs) if (A.Auto) AnimPlay(RJEnt(E), RJStr(A.Name));
}
void ARjRuntime::ModelPlay(const RJValue& V, const RJValue& Name, const RJValue& Loop, const RJValue& Speed) {
  RJEntity* E = V.E;
  const double Rate = RJAsNum(Speed);
  if (!E || E->Dead || !E->ModelMesh.IsValid() || Name.S.IsEmpty() || !std::isfinite(Rate) || Rate <= 0) return;
  const bool Loops = RJTruth(Loop);
  if (E->ModelClip == Name.S && E->ModelLoop == Loops && E->ModelSpeed == Rate) return;
  ModelStop(V);
  E->ModelClip = Name.S; E->ModelLoop = Loops; E->ModelSpeed = Rate;
  const FString ClipStem = E->ModelStem + TEXT("_") + Name.S;
  const FString Path = FString(TEXT("/Game/Imported/")) + ClipStem + TEXT(".") + ClipStem;
  UAnimSequence* Clip = LoadObject<UAnimSequence>(nullptr, *Path);
  if (!Clip || Clip->GetSkeleton() != E->ModelMesh->GetSkeletalMeshAsset()->GetSkeleton()) {
    UE_LOG(LogTemp, Warning, TEXT("[rj] 缺少匹配骨架的动作 %s；导入后将剪辑命名为 %s"), *Path, *ClipStem);
    return;
  }
  E->ModelMesh->PlayAnimation(Clip, Loops);
  E->ModelMesh->SetPlayRate(Rate);
}
void ARjRuntime::ModelStop(const RJValue& V) {
  RJEntity* E = V.E;
  if (!E) return;
  if (E->ModelMesh.IsValid()) E->ModelMesh->Stop();
  E->ModelClip.Empty();
}
RJValue ARjRuntime::ModelOn(const RJValue& V, const RJValue& Name) {
  RJEntity* E = V.E;
  return RJBool(E && !E->Dead && E->ModelClip == Name.S && E->ModelMesh.IsValid() && E->ModelMesh->IsPlaying());
}
void ARjRuntime::StepAnims(RJEntity* E, double Dt) {
  for (int32 i = 0; i < E->Adefs.Num(); i++) {
    FRJAnimState& St = E->An[i];
    if (!St.On) continue;
    const FRJAnimDef& A = E->Adefs[i];
    St.T += Dt;
    double Ts = St.T;
    if (A.Mode == 1 && A.D > 0) {
      if (Ts >= A.D) { Ts -= A.D * std::floor(Ts / A.D); St.T = Ts; }
    } else if (A.Mode == 2 && A.D > 0) {
      const double Period = 2 * A.D;
      if (Ts >= Period) { Ts -= Period * std::floor(Ts / Period); St.T = Ts; }
      if (Ts > A.D) Ts = Period - Ts;
    } else if (Ts >= A.D) { Ts = A.D; St.On = false; }
    if (A.HasPos) {
      const RJVec V = RJSample(A.Pos, Ts, A.Ease);
      RJValue& To = E->Parent ? E->Off : E->Pos;
      To.V.X += V.X - St.Lp.X; To.V.Y += V.Y - St.Lp.Y; To.V.Z += V.Z - St.Lp.Z;
      St.Lp = V;
    }
    if (A.HasRot) {
      const RJVec V = RJSample(A.Rot, Ts, A.Ease);
      E->Rot.V.X += V.X - St.Lr.X; E->Rot.V.Y += V.Y - St.Lr.Y; E->Rot.V.Z += V.Z - St.Lr.Z;
      St.Lr = V;
    }
    if (A.HasScale) {
      const RJVec V = RJSample(A.Scale, Ts, A.Ease);
      E->Scl.V.X = E->S0.X * V.X; E->Scl.V.Y = E->S0.Y * V.Y; E->Scl.V.Z = E->S0.Z * V.Z;
    }
    if (A.HasColor) {
      const RJVec V = RJSample(A.Color, Ts, A.Ease);
      auto Hex = [](double N) { return FString::Printf(TEXT("%02x"), (int)std::lround(std::max(0.0, std::min(255.0, N)))); };
      E->Tint = TEXT("#") + Hex(V.X) + Hex(V.Y) + Hex(V.Z);
    }
  }
}

// ===== 生成与销毁 =====
void ARjRuntime::RunFiltered(RJEntity* Self, RJEntity* Other, double Dt, const FRJHandler& H) {
  if (Self->Dead || Other->Dead) return;
  if (H.Filter.Len() && Other->Type != H.Filter) return;
  H.Fn(this, Self, Dt, Other);
}

RJEntity* ARjRuntime::SpawnEnt(const FString& Type, const RJValue* At, RJEntity* Parent, const FRJKid* Kid) {
  FRJTypeDesc* T = TYPES.Find(Type);
  if (!T) return nullptr;
  TUniquePtr<RJEntity> Owned = MakeUnique<RJEntity>();
  RJEntity* E = Owned.Get();
  E->Id = ++G.Seq;
  E->Type = Type;
  E->IsTrigger = T->IsTrigger;
  E->HasRB = T->HasRB;
  if (T->HasRB) E->RB = T->RB;
  E->Tag = T->Tags.Num() ? T->Tags[0] : Type;
  E->Start = T->Start;
  E->Update = T->Update;
  E->Collide = T->Collide;
  E->TriggerHandlers = T->TriggerHandlers;
  E->IsTrigger = T->IsTrigger;
  E->Timer = T->Timer;
  E->Input = T->Input;
  if (At) {
    E->Pos.V.X = At->V.X;
    E->Pos.V.Y = At->V.Y;
    E->Pos.V.Z = At->V.HasZ ? At->V.Z : 0.0;
  }
  if (T->HasRot) E->Rot = T->Rot;
  if (T->HasScale) E->Scl = T->Scale;
  InitEnt(E, *T, Parent, Kid);
  if (T->PropsInit) T->PropsInit(this, E);
  MakeMesh(E, *T);
  if (T->HasCollider && !T->ColliderNone) {
    E->HasCol = true;
    const FRJMeshDesc& C = T->Collider;
    const TMap<FString, double>& P = C.P;
    auto Num = [&P](const FString& K, double F) { return P.Contains(K) ? P[K] : F; };
    const RJVec& Ws0 = E->Ws;
    if (C.Shape == TEXT("sphere")) { const double r = Num(TEXT("radius"), 0.5); E->Col = RJVec{r * Ws0.X, r * Ws0.Y, r * Ws0.Z, true}; }
    else if (C.Shape == TEXT("capsule")) { const double r = Num(TEXT("radius"), 0.5); E->Col = RJVec{r * Ws0.X, Num(TEXT("height"), 1.8) / 2 * Ws0.Y, r * Ws0.Z, true}; }
    else if (C.Shape == TEXT("plane")) E->Col = RJVec{Num(TEXT("width"), 10.0) / 2 * Ws0.X, 0.05, Num(TEXT("height"), 10.0) / 2 * Ws0.Z, true};
    else if (C.Shape == TEXT("cylinder") || C.Shape == TEXT("cone")) { const double r = Num(TEXT("radius"), 0.5); E->Col = RJVec{r * Ws0.X, Num(TEXT("height"), 1.0) / 2 * Ws0.Y, r * Ws0.Z, true}; }
    else if (C.Shape == TEXT("torus")) { const double r = Num(TEXT("radius"), 0.5) + Num(TEXT("tube"), 0.15); E->Col = RJVec{r * Ws0.X, Num(TEXT("tube"), 0.15) * Ws0.Y, r * Ws0.Z, true}; }
    else E->Col = RJVec{Num(TEXT("width"), 1.0) / 2 * Ws0.X, Num(TEXT("height"), 1.0) / 2 * Ws0.Y, Num(TEXT("depth"), 1.0) / 2 * Ws0.Z, true};
  }
  if (T->HasAudio) E->AudioPath = T->AudioPath;
  G.Ents.Add(MoveTemp(Owned));
  for (const FRJKid& K : T->Kids) {
    RJEntity* C = SpawnEnt(K.Type, nullptr, E, &K);
    if (C && K.Name.Len()) E->Refs.Add(K.Name, C);
  }
  InitAnims(E);
  ApplyTransform(E);
  if (E->Start) E->Start(this, E, 0, nullptr);
  if (E->AudioPath.Len()) PlayPath(E->AudioPath, 0.7, T->AudioLoop);
  return E;
}

RJValue ARjRuntime::SpawnFromCall(const TArray<RJValue>& Args) {
  if (Args.Num() == 0) return RJNull();
  RJEntity* E = SpawnEnt(Args[0].S, Args.Num() > 1 ? &Args[1] : nullptr, nullptr, nullptr);
  return RJEnt(E);
}

void ARjRuntime::SweepDead() {
  KillOrphans();
  for (auto& E : G.Ents) {
    if (E->Dead && E->Alive) {
      E->Alive = false;
      if (E->Obj) E->Obj->Destroy();
    }
  }
  bool Any = false;
  for (auto& E : G.Ents) if (E->Dead) Any = true;
  if (Any) {
    G.Ents.RemoveAll([](const TUniquePtr<RJEntity>& E) { return E->Dead; });
    TSet<FString> Keys = G.Contacts;
    for (const FString& K : Keys) {
      FString A, B;
      K.Split(TEXT("|"), &A, &B);
      const int32 IA = FCString::Atoi(*A), IB = FCString::Atoi(*B);
      bool FA = false, FB = false;
      for (auto& E : G.Ents) { if (E->Id == IA) FA = true; if (E->Id == IB) FB = true; }
      if (!FA || !FB) G.Contacts.Remove(K);
    }
  }
}

void ARjRuntime::RestartGame() {
  for (auto& E : G.Ents) E->Dead = true;
  SweepDead();
  G.Contacts.Reset();
  G.Over = false;
  G.Result = G.Msg = TEXT("");
  G.Time = 0;
  G.Paused = false;
  for (int32 i = 0; i < W.Num(); i++) W[i] = false;
  S = InitS;
  for (const FRJInitial& I : INITIAL) {
    if (I.HasPos) { RJValue At = RJFromVec(I.Pos); SpawnEnt(I.Type, &At, nullptr, nullptr); }
    else if (I.At) { RJValue At = I.At(this); SpawnEnt(I.Type, &At, nullptr, nullptr); }
    else SpawnEnt(I.Type, nullptr, nullptr, nullptr);
  }
}

void ARjRuntime::EndGame(const RJValue& Result, const RJValue& Msg) {
  if (G.Over) return;
  G.Over = true;
  G.Result = Result.S;
  G.Msg = Msg.S;
}

RJEntity* ARjRuntime::FirstAlive(const FString& Type) {
  for (auto& E : G.Ents) if (E->Alive && E->Type == Type) return E.Get();
  for (auto& E : G.Ents) if (E->Alive) return E.Get();
  return nullptr;
}

// ===== 物理（与 RJ_PHYS3D / RJ_PHYS2D 一致）=====
static bool RJOverlap3(const RJEntity* A, const RJEntity* B) {
  return std::fabs(A->Pos.V.X - B->Pos.V.X) < A->Col.X + B->Col.X
    && std::fabs(A->Pos.V.Y - B->Pos.V.Y) < A->Col.Y + B->Col.Y
    && std::fabs(A->Pos.V.Z - B->Pos.V.Z) < A->Col.Z + B->Col.Z;
}
static bool RJOverlap2(const RJEntity* A, const RJEntity* B) {
  return std::fabs(A->Pos.V.X - B->Pos.V.X) < A->Col.X + B->Col.X
    && std::fabs(A->Pos.V.Y - B->Pos.V.Y) < A->Col.Y + B->Col.Y;
}
static void RJResolve(RJEntity* E, RJEntity* O, int32 Axis, double Dir) {
  const double EA = Axis == 0 ? E->Pos.V.X : Axis == 1 ? E->Pos.V.Y : E->Pos.V.Z;
  const double OA = Axis == 0 ? O->Pos.V.X : Axis == 1 ? O->Pos.V.Y : O->Pos.V.Z;
  const double EC = Axis == 0 ? E->Col.X : Axis == 1 ? E->Col.Y : E->Col.Z;
  const double OC = Axis == 0 ? O->Col.X : Axis == 1 ? O->Col.Y : O->Col.Z;
  const double Pen = EC + OC - std::fabs(EA - OA);
  if (Pen > 0) {
    if (Axis == 0) E->Pos.V.X -= Pen * Dir;
    else if (Axis == 1) E->Pos.V.Y -= Pen * Dir;
    else E->Pos.V.Z -= Pen * Dir;
  }
}
static bool RJBlocks(ARjRuntime* R, RJEntity* E, RJEntity* O) {
  return O != E && O->Alive && O->HasCol && !O->IsTrigger && !E->IsTrigger && !O->Parent && !R->SameTree(E, O);
}

void ARjRuntime::StepPhysics(double Dt) {
  const double GRAVITY = 9.8;
  for (auto& Ep : G.Ents) {
    RJEntity* E = Ep.Get();
    if (!E->Alive) continue;
    E->Grounded = false;
    if (E->Parent) {
      E->Vel.V.X = E->Vel.V.Y = E->Vel.V.Z = 0;
      E->Mv.V.X = E->Mv.V.Y = E->Mv.V.Z = 0;
      continue;
    }
    if (E->HasRB && !E->RB.Kinematic) E->Vel.V.Y -= GRAVITY * E->RB.Gravity * Dt;
    const double vx = E->Vel.V.X + E->Mv.V.X, vy = E->Vel.V.Y + E->Mv.V.Y, vz = E->Vel.V.Z + E->Mv.V.Z;
    if (E->HasCol) {
      E->Pos.V.X += vx * Dt;
      for (auto& Op : G.Ents) if (RJBlocks(this, E, Op.Get()) && RJOverlap3(E, Op.Get())) RJResolve(E, Op.Get(), 0, vx >= 0 ? 1 : -1);
      E->Pos.V.Z += vz * Dt;
      for (auto& Op : G.Ents) if (RJBlocks(this, E, Op.Get()) && RJOverlap3(E, Op.Get())) RJResolve(E, Op.Get(), 2, vz >= 0 ? 1 : -1);
      E->Pos.V.Y += vy * Dt;
      for (auto& Op : G.Ents) {
        RJEntity* O = Op.Get();
        if (!RJBlocks(this, E, O) || !RJOverlap3(E, O)) continue;
        if (vy <= 0 && E->Pos.V.Y >= O->Pos.V.Y) {
          const double Pen = E->Col.Y + O->Col.Y - std::fabs(E->Pos.V.Y - O->Pos.V.Y);
          E->Pos.V.Y += Pen;
          E->Vel.V.Y = 0;
          E->Grounded = true;
        } else {
          RJResolve(E, O, 1, vy >= 0 ? 1 : -1);
          if (vy > 0) E->Vel.V.Y = std::min(E->Vel.V.Y, 0.0);
        }
      }
    } else {
      E->Pos.V.X += vx * Dt; E->Pos.V.Y += vy * Dt; E->Pos.V.Z += vz * Dt;
    }
    E->Mv.V.X = E->Mv.V.Y = E->Mv.V.Z = 0;
    if (E->Pos.V.Y < -80) E->Dead = true;
  }
  SyncTree();
  for (int32 i = 0; i < G.Ents.Num(); i++) {
    RJEntity* A = G.Ents[i].Get();
    if (!A->Alive || !A->HasCol) continue;
    for (int32 j = i + 1; j < G.Ents.Num(); j++) {
      RJEntity* B = G.Ents[j].Get();
      if (!B->Alive || !B->HasCol || SameTree(A, B)) continue;
      const FString Key = FString::Printf(TEXT("%d|%d"), A->Id, B->Id);
      const bool Hit = RJOverlap3(A, B);
      const bool Was = G.Contacts.Contains(Key);
      if (Hit && !Was) {
        G.Contacts.Add(Key);
        const bool Trig = B->IsTrigger;
        for (const FRJHandler& H : A->Collide) RunFiltered(A, B, Dt, H);
        for (const FRJHandler& H : B->Collide) RunFiltered(B, A, Dt, H);
        if (Trig) {
          for (const FRJHandler& H : A->TriggerHandlers) RunFiltered(A, B, Dt, H);
          for (const FRJHandler& H : B->TriggerHandlers) RunFiltered(B, A, Dt, H);
        }
      } else if (!Hit && Was) {
        G.Contacts.Remove(Key);
      }
    }
  }
}

void ARjRuntime::StepPhysics2d(double Dt) {
  for (auto& Ep : G.Ents) {
    RJEntity* E = Ep.Get();
    if (!E->Alive) continue;
    if (E->Parent) { E->Vel.V.X = E->Vel.V.Y = 0; E->Mv.V.X = E->Mv.V.Y = 0; continue; }
    E->Pos.V.X += (E->Vel.V.X + E->Mv.V.X) * Dt;
    E->Pos.V.Y += (E->Vel.V.Y + E->Mv.V.Y) * Dt;
    const double Damp = std::exp(-4 * Dt);
    E->Vel.V.X *= Damp;
    E->Vel.V.Y *= Damp;
    if (E->HasCol) {
      for (auto& Op : G.Ents) {
        RJEntity* O = Op.Get();
        if (O == E || !O->Alive || !O->HasCol || O->IsTrigger || E->IsTrigger || O->Parent || SameTree(E, O)) continue;
        if (!RJOverlap2(E, O)) continue;
        const double px = E->Col.X + O->Col.X - std::fabs(E->Pos.V.X - O->Pos.V.X);
        const double py = E->Col.Y + O->Col.Y - std::fabs(E->Pos.V.Y - O->Pos.V.Y);
        if (px < py) E->Pos.V.X += px * (E->Pos.V.X >= O->Pos.V.X ? 1 : -1);
        else E->Pos.V.Y += py * (E->Pos.V.Y >= O->Pos.V.Y ? 1 : -1);
      }
    }
    E->Mv.V.X = E->Mv.V.Y = 0;
  }
  SyncTree();
  for (int32 i = 0; i < G.Ents.Num(); i++) {
    RJEntity* A = G.Ents[i].Get();
    if (!A->Alive || !A->HasCol) continue;
    for (int32 j = i + 1; j < G.Ents.Num(); j++) {
      RJEntity* B = G.Ents[j].Get();
      if (!B->Alive || !B->HasCol || SameTree(A, B)) continue;
      const FString Key = FString::Printf(TEXT("%d|%d"), A->Id, B->Id);
      const bool Hit = RJOverlap2(A, B);
      const bool Was = G.Contacts.Contains(Key);
      if (Hit && !Was) {
        G.Contacts.Add(Key);
        const bool Trig = B->IsTrigger;
        for (const FRJHandler& H : A->Collide) RunFiltered(A, B, Dt, H);
        for (const FRJHandler& H : B->Collide) RunFiltered(B, A, Dt, H);
        if (Trig) {
          for (const FRJHandler& H : A->TriggerHandlers) RunFiltered(A, B, Dt, H);
          for (const FRJHandler& H : B->TriggerHandlers) RunFiltered(B, A, Dt, H);
        }
      } else if (!Hit && Was) {
        G.Contacts.Remove(Key);
      }
    }
  }
}

// ===== 主循环 =====
void ARjRuntime::TickLogic(double Dt) {
  G.Time += Dt;
  // Handlers may append entities; TArray range iterators are invalidated by Add.
  for (int32 EntityIndex = 0; EntityIndex < G.Ents.Num(); ++EntityIndex) {
    RJEntity* E = G.Ents[EntityIndex].Get();
    if (!E->Alive) continue;
    for (FRJHandler& H : E->Input) { if (In.PressedKeys.Contains(H.Input)) H.Fn(this, E, Dt, nullptr); }
    if (E->Update) E->Update(this, E, Dt, nullptr);
    for (FRJHandler& H : E->Timer) {
      H.T += Dt;
      if (H.T >= H.Interval) { H.T = 0; H.Fn(this, E, Dt, nullptr); }
    }
    if (E->HasRotVel) {
      E->Rot.V.X += E->RotVel.X * Dt;
      E->Rot.V.Y += E->RotVel.Y * Dt;
      E->Rot.V.Z += E->RotVel.Z * Dt;
    }
    StepAnims(E, Dt);
  }
  if (DIM == TEXT("3d")) StepPhysics(Dt); else StepPhysics2d(Dt);
  SweepDead();
  if (WhensFn) WhensFn();
  if (DIM == TEXT("3d") && CAM.Mode == 1 && Cam) {
    RJEntity* T = FirstAlive(CAM.Target);
    if (T) {
      const double K = CamInit ? 1.0 - std::exp(-CAM.Lerp * Dt) : 1.0;
      CamInit = true;
      CamPos.X += (T->Pos.V.X * 100.0 - CamPos.X) * K;
      CamPos.Z += ((T->Pos.V.Y + CAM.Height) * 100.0 - CamPos.Z) * K;
      CamPos.Y += ((-T->Pos.V.Z - CAM.Distance) * 100.0 - CamPos.Y) * K;
      Cam->SetActorLocation(CamPos);
      Cam->SetActorRotation(UeLookAt(CamPos, UePos(T->Pos.V) + FVector(0, 0, 100)));
    }
  }
  for (auto& E : G.Ents) ApplyTransform(E.Get());
}

void ARjRuntime::Tick(float Dt) {
  Super::Tick(Dt);
  Dt = std::min((double)Dt, 0.05);
  if (!G.Paused && !G.Over) TickLogic(Dt);
  AfterFrame();
}

// ===== 随机数（平时引擎随机；种子模式与 rjcore 的 mulberry32 一致）=====
double ARjRuntime::Rnd() {
  if (!Seeded) return FMath::FRand();
  SeedState = (SeedState + 0x6d2b79f5u) & 0xffffffffu;
  uint32 T = (SeedState ^ (SeedState >> 15)) * (1u | SeedState);
  T = (T + ((T ^ (T >> 7)) * (61u | T))) ^ T;
  return (double)((T ^ (T >> 14)) & 0xffffffffu) / 4294967296.0;
}
RJValue ARjRuntime::Rand(const TArray<RJValue>& Args) {
  if (Args.Num() < 2) return RJNum(Rnd());
  return RJNum(RJAsNum(Args[0]) + Rnd() * (RJAsNum(Args[1]) - RJAsNum(Args[0])));
}
RJValue ARjRuntime::Randi(const RJValue& A, const RJValue& B) {
  return RJNum(std::floor(RJAsNum(A) + Rnd() * (RJAsNum(B) + 1.0 - RJAsNum(A))));
}

void ARjRuntime::Log(const RJValue& V) {
  UE_LOG(LogTemp, Display, TEXT("[rj] %s"), *RJToStr(V));
}

void ARjRuntime::PlayAudioByName(const RJValue& Name) {
  const FRJAudio* A = AUDIOS.Find(Name.S);
  if (A) PlayPath(A->Path, A->Volume, A->Loop);
}
void ARjRuntime::PlayPath(const FString& Path, double Volume, bool Loop) {
  FString Stem = Path;
  Stem.RemoveFromStart(TEXT("assets/"));
  const FString Asset = FString("/Game/Imported/") + FPaths::GetBaseFilename(Stem) + TEXT(".") + FPaths::GetBaseFilename(Stem);
  USoundWave* Wave = LoadObject<USoundWave>(nullptr, *Asset);
  if (!Wave) {
    UE_LOG(LogTemp, Warning, TEXT("[rj] 未找到音频资源 %s（请在 UE 编辑器里把 assets/ 导入 Content/Imported）"), *Asset);
    return;
  }
  UAudioComponent* Ac = UGameplayStatics::SpawnSound2D(this, Wave, (float)FMath::Clamp(Volume, 0.0, 1.0));
  if (Ac && Loop) Ac->SetBoolParameter(TEXT("Looping"), true);
}

// ===== 场景搭建 =====
static UStaticMesh* RJLoadMesh(const FString& Name) {
  return LoadObject<UStaticMesh>(nullptr, *(FString(TEXT("/Engine/BasicShapes/")) + Name + TEXT(".") + Name));
}

void ARjRuntime::MakeMesh(RJEntity* E, const FRJTypeDesc& Desc) {
  E->Obj = GetWorld()->SpawnActor<AActor>();
  USceneComponent* Root = E->Obj->GetRootComponent();
  if (!Root) {
    Root = NewObject<USceneComponent>(E->Obj);
    E->Obj->SetRootComponent(Root);
    Root->RegisterComponent();
  }
  if (!Desc.HasMesh) return;
  const FRJMeshDesc& M = Desc.Mesh;
  const FRJMat* Mat = MATS.Find(M.Mat);
  const double r = M.P.Contains(TEXT("radius")) ? M.P[TEXT("radius")] : 0.5;
  auto Num = [&M](const FString& K, double F) { return M.P.Contains(K) ? M.P[K] : F; };
  auto AddPart = [&](UStaticMesh* Mesh, const FVector& Scale, const FVector& Offset) {
    if (!Mesh) return;
    UStaticMeshComponent* C = NewObject<UStaticMeshComponent>(E->Obj);
    C->SetupAttachment(Root);
    C->RegisterComponent();
    C->SetStaticMesh(Mesh);
    C->SetRelativeScale3D(Scale);
    C->SetRelativeLocation(Offset);
    UMaterialInterface* Base = nullptr;
    if (Mat && !Mat->DreamShaderAsset.IsEmpty()) {
      const FSoftObjectPath Path(Mat->DreamShaderAsset);
      Base = Cast<UMaterialInterface>(Path.ResolveObject());
      if (!Base && FPackageName::DoesPackageExist(Path.GetLongPackageName())) Base = Cast<UMaterialInterface>(Path.TryLoad());
    }
    if (!Base && Mat) Base = LoadObject<UMaterialInterface>(nullptr, *Mat->Asset);
    if (!Base && Mat) UE_LOG(LogTemp, Warning, TEXT("[rj] 未找到生成材质 %s；请执行 Tools/import_assets.py"), *Mat->Asset);
    if (!Base) Base = LoadObject<UMaterialInterface>(nullptr, TEXT("/Engine/BasicShapes/BasicShapeMaterial.BasicShapeMaterial"));
    if (Base) {
      UMaterialInstanceDynamic* Dyn = UMaterialInstanceDynamic::Create(Base, C);
      const FString Hex = Mat ? Mat->Color : TEXT("#8fa4c8");
      Dyn->SetVectorParameterValue(TEXT("Color"), UeColor(Hex));
      C->SetMaterial(0, Dyn);
    }
  };
  const double w = Num(TEXT("width"), 1.0), h = Num(TEXT("height"), 1.0), d = Num(TEXT("depth"), 1.0);
  if (M.Shape == TEXT("box")) AddPart(RJLoadMesh(TEXT("Cube")), FVector(w, d, h), FVector::ZeroVector);
  else if (M.Shape == TEXT("sphere")) AddPart(RJLoadMesh(TEXT("Sphere")), FVector(r * 2, r * 2, r * 2), FVector::ZeroVector);
  else if (M.Shape == TEXT("capsule")) {
    const double hh = std::max(0.01, Num(TEXT("height"), 1.8) - 2 * r);
    AddPart(RJLoadMesh(TEXT("Cylinder")), FVector(r * 2, r * 2, hh), FVector::ZeroVector);
    AddPart(RJLoadMesh(TEXT("Sphere")), FVector(r * 2, r * 2, r * 2), FVector(0, 0, hh * 50));
    AddPart(RJLoadMesh(TEXT("Sphere")), FVector(r * 2, r * 2, r * 2), FVector(0, 0, -hh * 50));
  }
  else if (M.Shape == TEXT("cylinder")) AddPart(RJLoadMesh(TEXT("Cylinder")), FVector(r * 2, r * 2, h), FVector::ZeroVector);
  else if (M.Shape == TEXT("cone")) AddPart(RJLoadMesh(TEXT("Cone")), FVector(r * 2, r * 2, h), FVector::ZeroVector);
  else if (M.Shape == TEXT("plane")) AddPart(RJLoadMesh(TEXT("Plane")), FVector(w, h, 1.0), FVector::ZeroVector);
  else if (M.Shape == TEXT("model")) {
    const FString Stem = FPaths::GetBaseFilename(M.Path);
    const FString AssetPath = FString(TEXT("/Game/Imported/")) + Stem + TEXT(".") + Stem;
    UObject* Asset = LoadObject<UObject>(nullptr, *AssetPath);
    if (USkeletalMesh* SkeletalMesh = Cast<USkeletalMesh>(Asset)) {
      USkeletalMeshComponent* C = NewObject<USkeletalMeshComponent>(E->Obj);
      C->SetupAttachment(Root);
      C->RegisterComponent();
      C->SetSkeletalMesh(SkeletalMesh);
      E->ModelMesh = C; E->ModelStem = Stem;
    } else if (UStaticMesh* StaticMesh = Cast<UStaticMesh>(Asset)) {
      UStaticMeshComponent* C = NewObject<UStaticMeshComponent>(E->Obj);
      C->SetupAttachment(Root);
      C->RegisterComponent();
      C->SetStaticMesh(StaticMesh);
    } else UE_LOG(LogTemp, Warning, TEXT("[rj] 未找到静态或骨骼模型资源 %s（请在 UE 编辑器里导入并保留文件名）"), *AssetPath);
  }
  // 2d 的非 sprite 形状：Cube 压扁（厚度 0.1 米）
  if (DIM != TEXT("3d") && M.Shape != TEXT("plane") && M.Shape != TEXT("sphere")) {
    E->MeshScale = FVector(1.0, 0.1, 1.0);
  }
}

void ARjRuntime::ApplyTransform(RJEntity* E) {
  if (!E->Obj) return;
  E->Obj->SetActorLocation(UePos(E->Pos.V));
  const double D = 180.0 / PI;
  E->Obj->SetActorRotation(FRotator(-E->We.Z * D, E->We.Y * D, -E->We.X * D));
  const FVector ScaleV = UeScale(E->Ws);
  E->Obj->SetActorScale3D(FVector(ScaleV.X * E->MeshScale.X, ScaleV.Y * E->MeshScale.Y, ScaleV.Z * E->MeshScale.Z));
  if (E->Tint.Len() && E->Tint != E->TintOn) {
    E->TintOn = E->Tint;
    TArray<UStaticMeshComponent*> Parts;
    E->Obj->GetComponents<UStaticMeshComponent>(Parts);
    for (UStaticMeshComponent* C : Parts) {
      if (UMaterialInstanceDynamic* Dyn = Cast<UMaterialInstanceDynamic>(C->GetMaterial(0))) {
        Dyn->SetVectorParameterValue(TEXT("Color"), UeColor(E->Tint));
      }
    }
  }
}

void ARjRuntime::BuildWorld() {
  UWorld* World = GetWorld();
  FActorSpawnParameters Params;
  if (DIM == TEXT("3d")) {
    Cam = World->SpawnActor<ACameraActor>(Params);
    Cam->GetCameraComponent()->FieldOfView = (float)CAM.Fov;
    Cam->GetCameraComponent()->SetProjectionMode(ECameraProjectionMode::Perspective);
    if (CAM.Mode == 0) {
      const FVector At = UePos(RJVec{CAM.At[0], CAM.At[1], CAM.At[2], true});
      const FVector Look = UePos(RJVec{CAM.Look[0], CAM.Look[1], CAM.Look[2], true});
      Cam->SetActorLocation(At);
      Cam->SetActorRotation(UeLookAt(At, Look));
    } else {
      CamPos = UePos(RJVec{0, CAM.Height, CAM.Distance, true});
      Cam->SetActorLocation(CamPos);
      Cam->SetActorRotation(UeLookAt(CamPos, FVector::ZeroVector));
    }
    for (const FRJLight& L : LIGHTS) {
      if (L.Kind == 0) {
        ASkyLight* Sky = World->SpawnActor<ASkyLight>(Params);
        Sky->GetLightComponent()->SetIntensity((float)L.Intensity);
        Sky->GetLightComponent()->SetLightColor(UeColor(L.Color).ToFColor(true));
      } else if (L.Kind == 1) {
        ADirectionalLight* Sun = World->SpawnActor<ADirectionalLight>(Params);
        Sun->GetLightComponent()->SetIntensity((float)L.Intensity);
        Sun->GetLightComponent()->SetLightColor(UeColor(L.Color).ToFColor(true));
        const FVector Dir = UePos(RJVec{L.Dir[0], L.Dir[1], L.Dir[2], true});
        Sun->SetActorRotation(UeLookAt(Dir, FVector::ZeroVector));
      } else {
        APointLight* Point = World->SpawnActor<APointLight>(Params);
        Point->SetActorLocation(UePos(RJVec{L.At[0], L.At[1], L.At[2], true}));
        Point->PointLightComponent->SetIntensity((float)L.Intensity);
        Point->PointLightComponent->SetAttenuationRadius((float)(L.Range * 100.0));
        Point->PointLightComponent->SetLightColor(UeColor(L.Color).ToFColor(true));
      }
    }
    if (SKY.Fog > 0) {
      AExponentialHeightFog* Fog = World->SpawnActor<AExponentialHeightFog>(Params);
      Fog->GetComponent()->SetFogDensity((float)(SKY.Fog / 1000.0));
      Fog->GetComponent()->SetFogInscatteringColor(UeColor(SKY.Color).ToFColor(true));
    }
  } else {
    Cam = World->SpawnActor<ACameraActor>(Params);
    UCameraComponent* Cc = Cam->GetCameraComponent();
    Cc->SetProjectionMode(ECameraProjectionMode::Orthographic);
    Cc->OrthoWidth = (float)(EXT.W * 200.0);
    const FVector At = UePos(RJVec{0, 0, 100, true});
    Cam->SetActorLocation(At);
    Cam->SetActorRotation(UeLookAt(At, FVector::ZeroVector));
  }
  APlayerController* PC = World->GetFirstPlayerController();
  if (PC) PC->SetViewTarget(Cam);
}

void ARjRuntime::Boot() {
  SetupData();
  InitS = S;
  BuildWorld();
  for (const FRJInitial& I : INITIAL) {
    if (I.HasPos) { RJValue At = RJFromVec(I.Pos); SpawnEnt(I.Type, &At, nullptr, nullptr); }
    else if (I.At) { RJValue At = I.At(this); SpawnEnt(I.Type, &At, nullptr, nullptr); }
    else SpawnEnt(I.Type, nullptr, nullptr, nullptr);
  }
  UE_LOG(LogTemp, Display, TEXT("[rj] boot ok: %s, %d entities"), *DIM, G.Ents.Num());
  if (FParse::Param(FCommandLine::Get(), TEXT("rj-smoke"))) {
    FTimerHandle Handle;
    GetWorldTimerManager().SetTimer(Handle, FTimerDelegate::CreateWeakLambda(this, [this]() {
      UE_LOG(LogTemp, Display, TEXT("[rj] smoke ok: time=%.3f, %d entities"), G.Time, G.Ents.Num());
      FPlatformMisc::RequestExit(false);
    }), 3.0f, false);
  }
}

// ===== UI（AHUD Canvas 自绘）=====
static UFont* RJFont() {
  return GEngine ? GEngine->GetMediumFont() : nullptr;
}

void ARjHud::DrawHUD() {
  Super::DrawHUD();
  if (!R || !Canvas) return;
  const float W = Canvas->SizeX, H = Canvas->SizeY;
  Buttons.Reset();
  auto Anchor = [&](const FRJUiItem& Item, float BW, float BH, float& X, float& Y) {
    if (Item.AtIsPoint) { X = W / 2 + Item.AtX; Y = H / 2 - Item.AtY; return; }
    const FString& A = Item.At;
    const float Pad = 12;
    if (A == TEXT("topLeft")) { X = Pad; Y = Pad; }
    else if (A == TEXT("top")) { X = (W - BW) / 2; Y = Pad; }
    else if (A == TEXT("topRight")) { X = W - BW - Pad; Y = Pad; }
    else if (A == TEXT("left")) { X = Pad; Y = (H - BH) / 2; }
    else if (A == TEXT("center")) { X = (W - BW) / 2; Y = (H - BH) / 2; }
    else if (A == TEXT("right")) { X = W - BW - Pad; Y = (H - BH) / 2; }
    else if (A == TEXT("bottomLeft")) { X = Pad; Y = H - BH - Pad; }
    else if (A == TEXT("bottom")) { X = (W - BW) / 2; Y = H - BH - Pad; }
    else { X = W - BW - Pad; Y = H - BH - Pad; }
  };
  for (int32 i = 0; i < R->UIS.Num(); i++) {
    const FRJUiItem& Item = R->UIS[i];
    if (Item.K == TEXT("text")) {
      const FString Str = Item.Get ? RJToStr(Item.Get(R)) : Item.Text;
      float X, Y;
      Anchor(Item, Str.Len() * Item.Size * 0.6f, Item.Size + 8, X, Y);
      DrawText(Str, UeColor(Item.Color), X, Y, RJFont(), (float)Item.Size / 16.0f);
    } else if (Item.K == TEXT("button")) {
      float X, Y;
      Anchor(Item, 160, 48, X, Y);
      DrawRect(UeColor(TEXT("#1c2b45")), X, Y, 160, 48);
      DrawText(Item.Text, UeColor(TEXT("#eaf2ff")), X + 12, Y + 12, RJFont(), 1.2f);
      Buttons.Add({X, Y, 160, 48, i});
    } else if (Item.K == TEXT("bar")) {
      float X, Y;
      Anchor(Item, (float)Item.Width, 12, X, Y);
      DrawRect(FLinearColor(1.0f, 1.0f, 1.0f, 0.15f), X, Y, (float)Item.Width, 12);
      const double Ratio = Item.Get ? FMath::Clamp(RJAsNum(Item.Get(R)), 0.0, 1.0) : 0.0;
      DrawRect(UeColor(Item.Color), X, Y, (float)(Item.Width * Ratio), 12);
    }
  }
  if (R->G.Over) {
    DrawRect(FLinearColor(0.039f, 0.055f, 0.094f, 0.72f), 0, 0, W, H);
    const FString Title = R->G.Result == TEXT("win") ? TEXT("胜利") : TEXT("失败");
    DrawText(Title, UeColor(TEXT("#eaf2ff")), W / 2 - 60, H / 2 - 90, RJFont(), 2.5f);
    DrawText(R->G.Msg, UeColor(TEXT("#9eb2d0")), W / 2 - 100, H / 2 - 30, RJFont(), 1.4f);
    const float X = W / 2 - 100, Y = H / 2 + 20;
    DrawRect(UeColor(TEXT("#1c2b45")), X, Y, 200, 52);
    DrawText(TEXT("再来一局"), UeColor(TEXT("#eaf2ff")), X + 50, Y + 14, RJFont(), 1.4f);
    Buttons.Add({X, Y, 200, 52, -1});
  }
}

bool ARjHud::Click(float X, float Y) {
  for (const FRJButton& B : Buttons) {
    if (X >= B.X && X <= B.X + B.W && Y >= B.Y && Y <= B.Y + B.H) {
      if (B.Index < 0) { if (R) R->RestartGame(); }
      else if (R && R->UIS[B.Index].On) R->UIS[B.Index].On(R);
      return true;
    }
  }
  return false;
}
`;
