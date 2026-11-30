package pipeline.core

import org.apache.spark.sql.types.{DecimalType, StructField, StructType}
import org.apache.spark.sql.{DataFrame, SparkSession}

/** Tabela externa no catálogo (Hive/Glue) apontando para o manifesto da tabela Delta, para o Athena ler. */
object Catalog {
  val PartitionsPerStatement = 100

  private def sqlType(f: StructField): String = f.dataType match {
    case d: DecimalType => s"decimal(${d.precision},${d.scale})"
    case other =>
      val simple = other.simpleString
      Map("integer" -> "int", "long" -> "bigint", "short" -> "smallint", "byte" -> "tinyint").getOrElse(simple, simple)
  }

  private def quote(text: String): String = text.take(255).replace("\\", "\\\\").replace("'", "\\'")

  private def column(f: StructField, comments: Map[String, String]): String =
    s"`${f.name}` ${sqlType(f)}" + comments.get(f.name).map(n => s" COMMENT '${quote(n)}'").getOrElse("")

  /** Cria a tabela se ainda não existir e acrescenta as colunas novas se já existir. */
  def ensureTable(spark: SparkSession, name: String, schema: StructType, partitions: Seq[String], path: String,
                  comment: String = "", comments: Map[String, String] = Map.empty): Unit = {
    val data = schema.fields.filterNot(f => partitions.contains(f.name))
    if (!spark.catalog.tableExists(name)) {
      val parts = schema.fields.filter(f => partitions.contains(f.name))
      spark.sql(
        s"CREATE EXTERNAL TABLE IF NOT EXISTS $name (" + data.map(column(_, comments)).mkString(", ") + ")" +
          (if (comment.nonEmpty) s" COMMENT '${quote(comment)}'" else "") +
          " PARTITIONED BY (" + parts.map(column(_, comments)).mkString(", ") + ")" +
          " ROW FORMAT SERDE 'org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe'" +
          " STORED AS INPUTFORMAT 'org.apache.hadoop.hive.ql.io.SymlinkTextInputFormat'" +
          " OUTPUTFORMAT 'org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat'" +
          s" LOCATION '${path.stripSuffix("/")}/_symlink_format_manifest/'")
    } else {
      val known = spark.catalog.listColumns(name).collect().map(_.name).toSet
      val fresh = data.filterNot(f => known.contains(f.name))
      if (fresh.nonEmpty)
        spark.sql(s"ALTER TABLE $name ADD COLUMNS (" + fresh.map(column(_, comments)).mkString(", ") + ")")
    }
  }

  /** Registra no catálogo só as partições presentes nesta carga (sem MSCK REPAIR). Devolve quantas. */
  def addPartitions(spark: SparkSession, name: String, df: DataFrame, partitions: Seq[String]): Int = {
    val values = df.select(partitions.map(df.col): _*).distinct().collect().map(r => r.toSeq.map(v => s"$v"))
    values.grouped(PartitionsPerStatement).foreach { chunk =>
      val specs = chunk.map(row => partitions.zip(row).map { case (p, v) => s"$p='$v'" }.mkString("PARTITION (", ", ", ")"))
      spark.sql(s"ALTER TABLE $name ADD IF NOT EXISTS " + specs.mkString(" "))
    }
    values.length
  }
}
