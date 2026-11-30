package pipeline.core

import org.apache.spark.sql.Column
import org.apache.spark.sql.functions._
import org.apache.spark.sql.types._

/** Expressões de conversão de cada coluna, montadas para caber num único select. */
object Casting {
  val TrueValues: Seq[String] = Seq("s", "S", "y", "Y", "1", "true", "TRUE", "True")
  val FalseValues: Seq[String] = Seq("n", "N", "0", "false", "FALSE", "False")

  /** Deixa um texto de data e hora no formato que to_timestamp entende (tira espaços, / vira -, espaço vira T). */
  def tidyTimestamp(c: Column): Column = {
    val text = trim(c)
    val iso = regexp_replace(regexp_replace(text, "/", "-"), "^(\\d{4}-\\d{2}-\\d{2}) +", "$1T")
    when(length(text) >= 16, iso).otherwise(text)
  }

  private def byType(c: Column, dataType: DataType): Column = dataType match {
    case StringType     => upper(trim(c))
    case _: NumericType => c.cast(dataType)
    case DateType       => to_date(c)
    case TimestampType  => to_timestamp(tidyTimestamp(c))
    case BooleanType    => when(c.isin(TrueValues: _*), lit(true)).when(c.isin(FalseValues: _*), lit(false))
    case other          => c.cast(other)
  }

  def castExpr(name: String, dataType: DataType, cast: Option[String], sourceFormat: Option[String] = None): Column = {
    val c = col(name)
    (cast, dataType) match {
      case (None, _)                => c
      case (Some("centavos"), _)    => (c.cast(DecimalType(38, 0)) / lit(100)).cast(dataType)
      case (Some("format"), DateType) if sourceFormat.isDefined      => to_date(c, sourceFormat.get)
      case (Some("format"), TimestampType) if sourceFormat.isDefined => to_timestamp(tidyTimestamp(c), sourceFormat.get)
      case _                        => byType(c, dataType)
    }
  }
}
